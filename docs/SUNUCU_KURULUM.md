# GÖKVATAN merkezi sunucusu — kurulum ve işletim

Bu belge, birden fazla istasyonun (kule, harekât, yer hizmetleri, güvenlik birimi) aynı personel hesaplarını,
oturumları, politikayı ve kayıtları paylaştığı **merkezi sunucu** kurulumunu anlatır. Tek bilgisayarda çalışan
kurulumlarda sunucu gerekmez; program varsayılan olarak yerel modda çalışır.

---

## 1. Mimari

```
 İstasyon (main.py)  ──HTTPS──┐
 İstasyon (main.py)  ──HTTPS──┼──>  gokvatan_server.py (FastAPI)  ──>  PostgreSQL
 Yönetim paneli      ──HTTPS──┘          (kimlik, yetki, kayıt)        (veya SQLite)
```

v5.0 ile bütün güvenlik kararları **sunucuda** verilir:

| Konu | Nerede |
|---|---|
| PIN doğrulama, hatalı deneme sayacı, hesap kilitleme | Sunucu |
| Oturum açma / yoklama / sonlandırma | Sunucu |
| Yetki (kim hangi belgeyi, kaydı okuyup yazabilir) | Sunucu (`cockpit_ai/server/rules.py`) |
| Kaydın kim tarafından, hangi istasyondan yazıldığı | Sunucu ekler; istemcinin söylediği kabul edilmez |
| Kayıt zinciri (hash) ve doğrulaması | Sunucu |
| Politika ve bildirim kuralı değişikliği kaydı | Sunucu |
| E-posta bildirimi: alıcılar, gönderim, üst kademeye iletme | Sunucu (SMTP ayarı ve parolası yalnızca sunucuda) |
| Dört göz ilkesi (rol, hesap silme, politika için ikinci yetkili onayı) | Sunucu (onay yoksa HTTP 428) |

İstemciye PIN özeti gönderilmez. İstemcinin bilgisayarı ele geçirilse bile, istasyon anahtarıyla
yönetici hesabı oluşturulamaz, başkası adına kayıt yazılamaz, başkalarının denetim kayıtları okunamaz.

### Kimlik bilgileri

- **İstasyon anahtarı** (`X-Station-Key`): bilgisayarı tanıtır. Sunucuda yalnızca SHA-256 özeti tutulur.
  İstasyon başına ayrıdır; çalınan istasyonun anahtarı tek komutla iptal edilir.
- **Personel jetonu** (`Authorization: Bearer`): sicil + PIN ile girişte sunucu verir. Jeton o istasyona ve
  o oturuma bağlıdır; başka bilgisayara taşınırsa geçersizdir. Oturum sonlandırıldığında, hesap askıya
  alındığında veya silindiğinde jeton hemen geçersiz olur. Personelin rolü her istekte sunucudan okunur;
  rol değişikliği yeniden giriş gerektirmeden uygulanır.

---

## 2. Gereksinimler

- Python 3.10 veya üstü
- Sunucu paketleri: `pip install -r requirements-server.txt` (FastAPI, Uvicorn, SQLAlchemy, psycopg)
- Üretim için **PostgreSQL 13+** önerilir. Deneme ve küçük kurulumlar için SQLite yeterlidir (ek kurulum yok).
- HTTPS için bir sertifika (kurumun iç sertifika otoritesinden veya kendi imzalı).

İstemci bilgisayarlarına sunucu paketleri gerekmez.

---

## 3. PostgreSQL hazırlığı

```sql
CREATE ROLE gokvatan LOGIN PASSWORD '<güçlü parola>';
CREATE DATABASE gokvatan OWNER gokvatan;
```

Tablolar sunucu ilk açıldığında oluşturulur (`gv_docs`, `gv_logs`, `gv_log_heads`, `gv_stations`, `gv_tokens`).

Veritabanı adresini parolası komut satırında görünmesin diye ortam değişkeniyle verin:

```bash
# Linux
export GOKVATAN_DB_URL='postgresql://gokvatan:<parola>@db-sunucu:5432/gokvatan'
# Windows (PowerShell)
$env:GOKVATAN_DB_URL = 'postgresql://gokvatan:<parola>@db-sunucu:5432/gokvatan'
```

Adres verilmezse SQLite kullanılır: `GOKVATAN/sunucu/gokvatan.db`. `--db yol/gokvatan.db` ile başka bir
dosya seçilebilir.

---

## 4. HTTPS sertifikası

Üretimde sunucu **yalnızca HTTPS** ile çalıştırılmalıdır; aksi halde PIN'ler ağda şifresiz gider (sunucu
TLS'siz açılırken uyarı verir). Kurumun iç sertifika otoritesi yoksa kendi imzalı sertifika üretilebilir:

```bash
openssl req -x509 -newkey rsa:3072 -nodes -days 825 \
  -keyout sunucu.key -out sunucu.crt -subj "/CN=gokvatan.havalimani.local" \
  -addext "subjectAltName=DNS:gokvatan.havalimani.local,IP:10.0.0.20"
```

`subjectAltName` istasyonların bağlanacağı adı veya IP'yi içermelidir. Kendi imzalı sertifikada
`sunucu.crt` dosyası istasyonlara **kök sertifika** olarak verilir. Python 3.10+ en az TLS 1.2 kullanır.
`sunucu.key` dosyasını yalnızca sunucu hesabı okuyabilmelidir.

---

## 5. İlk kurulum

```bash
pip install -r requirements-server.txt

# 1) İstasyonları tanımla (anahtar yalnızca bir kez gösterilir)
python gokvatan_server.py --add-station TWR-01
python gokvatan_server.py --add-station OPS-01
python gokvatan_server.py --add-station SOC-01

# 2) İlk sistem yöneticisi — iki yoldan biri:
#    a) Sunucuda (PIN sorulur, ekranda görünmez)
python gokvatan_server.py --create-admin 1001 --name "Ad Soyad"
#    b) Ya da ilk istasyonda program açılınca "İlk kurulum — sistem yöneticisi" ekranından

# 3) (İsteğe bağlı) Bu bilgisayarda yerel modda birikmiş verileri aktar
python gokvatan_server.py --import-local

# 4) Sunucuyu başlat
python gokvatan_server.py --host 0.0.0.0 --port 8790 --cert sunucu.crt --key sunucu.key
```

Ayarlar ortam değişkeniyle de verilebilir: `GOKVATAN_HOST`, `GOKVATAN_PORT`, `GOKVATAN_DB_URL`,
`GOKVATAN_TLS_CERT`, `GOKVATAN_TLS_KEY`.

İlk kurulum ekranı ve `--create-admin` yalnızca sunucuda **hiç hesap yokken** çalışır; sonraki personel
*Personel ve erişim* modülünden veya `admin_app.py` yönetim panelinden eklenir.

### Docker ile kurulum

Depodaki `Dockerfile` ve `docker-compose.yml`, sunucuyu PostgreSQL 16 ile birlikte konteynerde çalıştırır.
Gereken: Docker Engine 23+ ve Docker Compose v2.

```bash
cp .env.example .env                 # POSTGRES_PASSWORD'ü uzun, rastgele bir parolayla değiştirin
mkdir tls && cp sunucu.crt sunucu.key tls/
sudo chown 10001 tls/sunucu.key && chmod 600 tls/sunucu.key   # konteyner kullanıcısı (uid 10001) okuyabilsin
# .env içinde: GOKVATAN_TLS_CERT=/tls/sunucu.crt ve GOKVATAN_TLS_KEY=/tls/sunucu.key
docker compose up -d --build
docker compose ps                    # db ve server "healthy" olmalı

docker compose exec server python gokvatan_server.py --add-station OPS-01
docker compose exec -it server python gokvatan_server.py --create-admin 1001 --name "Ad Soyad"
```

- **Güvenlik**: sunucu yetkisiz kullanıcıyla (uid 10001) çalışır; kök dosya sistemi salt okunurdur, program
  dosyaları değiştirilemez, tüm Linux yetkileri (capability) kaldırılmıştır, yetki yükseltme kapalıdır.
  PostgreSQL dışarıya açılmaz; yalnızca sunucu konteyneri erişir.
- **Veriler** adlandırılmış birimlerde kalır: `gokvatan-db` (PostgreSQL), `gokvatan-data` (`/data`: e-posta
  sunucusu ayarı, yedekler). Konteynerler silinip yeniden oluşturulsa da veriler korunur;
  `docker compose down -v` birimleri de siler, **kullanmayın**.
- **Sağlık denetimi**: `python gokvatan_server.py --healthcheck` sunucuyu ve veritabanı bağlantısını yoklar;
  `docker compose ps` sonucu bunu gösterir. `/v2/health` veritabanına ulaşılamazsa HTTP 503 döner.
- **Yedek**: `docker compose exec server python gokvatan_server.py --backup /data/yedek/gokvatan_$(date +%F).zip`,
  sonra `docker compose cp server:/data/yedek ./yedek` ile sunucu bilgisayarına alınır.
- **Güncelleme**: yeni sürümü indirip önce yedek alın, sonra `docker compose up -d --build`. Şema değişikliği
  olan sürümlerde CHANGELOG'daki güncelleme notunu izleyin.
- **Kurumsal TLS denetim vekil sunucusu**: derleme sırasında PyPI'ye erişim kurumun kök sertifikasını
  gerektiriyorsa, sertifika imaja yazılmadan gizli olarak verilir:
  `docker build --secret id=kurum_ca,src=kurum-kok.crt -t gokvatan-sunucu .` ve ardından
  `docker compose up -d` (derlenmiş imaj kullanılır).
- **Hız sınırı ve ağ adresi**: Docker'ın port yayınlama yöntemine göre sunucu istemcinin gerçek IP adresini
  görmeyebilir (tüm istasyonlar tek adresten geliyor görünür). Bu durumda adres başına sınır tüm istasyonları
  birlikte sayar; `GOKVATAN_LIMIT_ADDRESS` yükseltilmeli veya konteyner `network_mode: host` ile çalıştırılmalıdır.

### Linux hizmeti (systemd)

```bash
sudo ./deploy/linux/install-server.sh --db-url 'postgresql://gokvatan:<parola>@db-sunucu:5432/gokvatan' \
     --cert sunucu.crt --key sunucu.key
sudo gokvatan-sunucu --add-station OPS-01
sudo gokvatan-sunucu --create-admin 1001 --name "Ad Soyad"
sudo systemctl start gokvatan-server && sudo gokvatan-sunucu --healthcheck
journalctl -u gokvatan-server -f
```

- Sunucu `gokvatan` sistem kullanıcısıyla çalışır; program `/opt/gokvatan-sunucu` (root'a ait, salt okunur; istasyon
  kurulumundan ayrı, ikisi aynı bilgisayarda bulunabilir), veri
  `/var/lib/gokvatan`, ayarlar `/etc/gokvatan/sunucu.env` (yalnızca root ve gokvatan okur; veritabanı parolası
  burada), TLS anahtarı `/etc/gokvatan/tls` (yalnızca gokvatan okur).
- Hizmet birimi (`deploy/linux/gokvatan-server.service`) sıkılaştırılmıştır: dosya sisteminin geri kalanı salt
  okunur, ev klasörleri görünmez, ayrıcalık kazanılamaz, tüm yetkiler (capability) kaldırılmıştır
  (`systemd-analyze security` değerlendirmesi: 3.0 OK).
- `gokvatan-sunucu` yönetim komutu `gokvatan_server.py`'yi sunucu kullanıcısı ve ayarlarıyla çalıştırır
  (istasyon, yönetici, yedek, doğrulama komutlarının hepsi).

### Windows hizmeti

[NSSM](https://nssm.cc) indirilir, ardından yönetici PowerShell'inde:

```powershell
powershell -ExecutionPolicy Bypass -File deploy\windows\install-server.ps1 -Nssm C:\araclar\nssm.exe `
    -DbUrl 'postgresql://gokvatan:<parola>@db-sunucu:5432/gokvatan' -Cert C:\kurulum\sunucu.crt -KeyFile C:\kurulum\sunucu.key
& "C:\Program Files\GOKVATAN-Sunucu\gokvatan-sunucu.cmd" --add-station OPS-01
& "C:\Program Files\GOKVATAN-Sunucu\gokvatan-sunucu.cmd" --create-admin 1001 --name "Ad Soyad"
Start-Service GOKVATAN-Sunucu
```

- Hizmet `GOKVATAN-Sunucu`, **LOCAL SERVICE** hesabıyla ve otomatik başlar; çökerse 5 sn sonra yeniden başlar.
- Ayarlar `C:\ProgramData\GOKVATAN-Sunucu\sunucu.env` dosyasındadır ve hizmet bunu `--env-file` ile okur. Hizmet
  ortam değişkenleri kayıt defterinde diğer kullanıcılarca okunabildiği için veritabanı parolası oraya yazılmaz;
  dosyayı yalnızca yöneticiler, SYSTEM ve hizmet hesabı okuyabilir.
- Günlükler `C:\ProgramData\GOKVATAN-Sunucu\logs\sunucu.log` (UTF-8; hizmet başlarken 10 MB'ı aşmışsa döndürülür).
  Hizmet durdurulurken 30 sn içinde kapanmazsa kurulum betiği süreç ağacını sonlandırır. Güvenlik duvarında gelen
  bağlantıya yalnızca etki alanı ve özel ağ profillerinde izin verilir.
- `--env-file` her platformda kullanılabilir: `python gokvatan_server.py --env-file sunucu.env` (ya da
  `GOKVATAN_ENV_FILE`). Ortamda zaten tanımlı değişkenler dosyadakilere üstün gelir.

### İstasyonu sunucuya bağlama

İstasyonlar `deploy/` altındaki kurulum betikleriyle kurulur ve sunucu adresi kurulumda bilgisayar geneline
yazılır (`docs/ISTASYON_KURULUM.md`). Elle ayar için:

İstasyonda **Dosya → İstasyon ve sunucu bağlantısı…** (oturum açmadan: `python main.py --istasyon`):

1. *Merkezi sunucu* seçilir.
2. Sunucu adresi (`https://gokvatan.havalimani.local:8790`), istasyon anahtarı ve gerekiyorsa kök sertifika
   (`sunucu.crt`) girilir.
3. *Bağlantıyı sına*: sunucuya ulaşıldığını, anahtarın kabul edildiğini ve sunucudaki istasyon adını gösterir.
4. Kaydedip uygulama yeniden başlatılır.

### 4.x sunucusundan geçiş

4.x sunucusu ile 5.0 istasyonları (ve tersi) birlikte çalışmaz; sunucu ve istasyonlar aynı bakım penceresinde
güncellenir.

```bash
# 4.x sunucusunu durdurun, veritabanı dosyasını yedekleyin
python gokvatan_server.py --import-v4 /yol/eski/gokvatan.db                     # varsayılan SQLite'a
python gokvatan_server.py --db "$GOKVATAN_DB_URL" --import-v4 /yol/eski/gokvatan.db   # PostgreSQL'e
python gokvatan_server.py --verify
```

Aktarılanlar: hesaplar (PIN'ler dahil; personel aynı PIN'le girer), politika, bildirim kuralları, tüm kayıtlar
(sunucu zincirine `imported: true` ile yeniden bağlanır; özgün zincir aktarmadan önce denetlenir) ve istasyonlar
(anahtar özetleri aynen taşınır; istasyonlarda anahtar değiştirmek gerekmez). Açık oturumlar aktarılmaz.
Yalnızca boş belge, boş kayıt türü ve tanımsız istasyon adı aktarılır; komut tekrar çalıştırılırsa bir şey
değişmez. 5.0 sunucusu 4.x ile aynı varsayılan dosyayı açarsa eski verinin aktarılmadığını açılışta bildirir.

---

## 6. Günlük işletim

| İş | Komut |
|---|---|
| İstasyonları ve son bağlantı zamanlarını listele | `python gokvatan_server.py --list-stations` |
| Çalınan / emekli istasyonun anahtarını iptal et (açık oturumları da kapanır) | `python gokvatan_server.py --remove-station TWR-01` |
| İstasyon anahtarını yenile | `python gokvatan_server.py --add-station TWR-01` |
| Tüm kayıt zincirlerini doğrula (bozuksa çıkış kodu 1) | `python gokvatan_server.py --verify` |
| Sunucu durumu (kayıtlar, zincirler, istasyonlar, oturumlar, son yedek, son 24 saatin güvenlik olayları) | `python gokvatan_server.py --status` |
| API belgesini aç (yalnızca test ortamında) | `--api-docs` → `/v2/docs` |

Sunucu açılış ve kapanışı denetim kaydına `SERVER_START` / `SERVER_STOP` olarak yazılır (`station: SUNUCU`).

Aynı durum, `security.manage` izinli personele *Güvenlik operasyon merkezi → Sunucu durumu* sekmesinde gösterilir
(`GET /v2/admin/status`). Sekme ayrıca çalışan sunucuya ait bilgileri verir: çalışma süresi, TLS, istemci denetimi
kipi, şu an hız sınırıyla engelli kaynaklar ve üst kademeye iletme döngüsünün son çalışması. *Zincirleri doğrula*
tüm kayıtları baştan denetler ve denetim kaydına `SERVER_VERIFY` yazar. Uyarı verilen durumlar: veritabanına
ulaşılamıyor, bozuk zincir, yedek hiç alınmamış ya da 26 saatten eski, son 24 saatte hız sınırı engeli veya
değiştirilmiş istemci bildirimi, TLS kapalı.

### Yedekleme ve geri yükleme

GÖKVATAN'ın kendi yedeği veritabanı türünden bağımsızdır ve **sunucu çalışırken** alınabilir:

```bash
python gokvatan_server.py --backup /yedek/gokvatan_$(date +%F).zip     # yedek al
python gokvatan_server.py --check-backup /yedek/gokvatan_2026-12-28.zip # geri yüklemeden denetle
python gokvatan_server.py --db <yeni-veritabanı> --restore /yedek/gokvatan_2026-12-28.zip
python gokvatan_server.py --db <yeni-veritabanı> --verify
```

- Yedek tutarlıdır: her kaydın zincir başı önce okunur, kayıtlar o sıraya kadar alınır; zincir bozuksa yedek
  alınmaz (önce `--verify` ile inceleyin).
- Arşivde her dosyanın SHA-256 özeti bulunur; `--check-backup` ve `--restore` hem özetleri hem kayıt zincirlerini
  denetler. Değiştirilmiş veya eksik yedek geri yüklenmez.
- Geri yükleme yalnızca **boş** veritabanına yapılır (dolu veritabanının üzerine yazılmaz). İstasyon anahtarları
  değişmez; personel jetonları ve açık oturumlar yedekte yoktur, herkes yeniden giriş yapar. Geri yükleme
  denetim kaydına `SERVER_RESTORE` olarak yazılır.
- **SQLite'tan PostgreSQL'e geçiş** aynı yoldan yapılır: SQLite sunucusundan `--backup`, PostgreSQL'e
  `--db postgresql://… --restore`.
- E-posta sunucusu ayarı (parola içerir) yedekte yoktur; sunucu bilgisayarındaki `GOKVATAN/config/` klasörü
  ayrıca ve şifreli olarak yedeklenir.
- Yedek dosyası hesapların PIN özetlerini içerir ve yalnızca sahibine okunur (0600) yazılır. Yedekler şifreli
  diskte veya şifreli arşivde (ör. `gpg --symmetric`, BitLocker / LUKS biriminde) saklanmalıdır.
- Zamanlanmış görev örneği (Linux, root'un crontab'ı, her gece 02:15; hedef klasör `gokvatan` kullanıcısına yazılabilir
  olmalı): `15 2 * * * gokvatan-sunucu --backup /var/backups/gokvatan/gokvatan_$(date +\%F).zip`. Windows'ta Görev
  Zamanlayıcı ile `gokvatan-sunucu.cmd --backup …` (SYSTEM hesabıyla).

Veritabanının kendi araçları da kullanılabilir (PostgreSQL: `pg_dump -Fc`, SQLite: `sqlite3 gokvatan.db
".backup yedek.db"`); bu durumda geri yükleme sonrasında `--verify` çalıştırılır.

### Veri şifreleme

GÖKVATAN veritabanı içeriğini ayrıca şifrelemez; şifreleme katmanları şunlardır:

| Katman | Nasıl |
|---|---|
| Ağ | İstasyon ↔ sunucu HTTPS (TLS 1.2+). PostgreSQL ayrı bilgisayardaysa sunucu ↔ veritabanı bağlantısında da TLS: adrese `?sslmode=verify-full&sslrootcert=kok.crt` eklenir. |
| Disk | Sunucu ve veritabanı bilgisayarında tam disk şifreleme: Windows BitLocker, Linux LUKS (dm-crypt). Disk çalınırsa veri okunamaz. |
| Yedek | Yedek dosyaları şifreli birimde veya `gpg --symmetric --cipher-algo AES256 yedek.zip` ile şifrelenmiş saklanır; parola ayrı kişide tutulur. |
| PIN'ler | Hiçbir yerde açık tutulmaz: PBKDF2-SHA256 (200 000 tekrar, kişiye özel tuz) özeti. |
| Erişim | PostgreSQL kullanıcısı yalnızca `gokvatan` veritabanına yetkili; veritabanı portu yalnızca sunucu bilgisayarına açık (`pg_hba.conf`, güvenlik duvarı). |

### Giriş hız sınırı

Hesap başına kilitleme (politikadaki *ardışık hatalı deneme* sınırı) tek bir sicile yönelik denemeyi durdurur.
Sunucu ayrıca **kaynak başına** hatalı denemeleri sayar; böylece bir istasyondan çok sayıda farklı sicile PIN
denenmesi (sicil taraması) ve geçersiz istasyon anahtarı denemeleri de durur:

| Kaynak | Varsayılan | Ortam değişkeni (`sınır/pencere sn/engel sn`) |
|---|---|---|
| İstasyon başına hatalı PIN | 5 dk'da 10 → 5 dk engel | `GOKVATAN_LIMIT_STATION=10/300/300` |
| Ağ adresi başına hatalı PIN | 5 dk'da 20 → 10 dk engel | `GOKVATAN_LIMIT_ADDRESS=20/300/600` |
| Ağ adresi başına geçersiz istasyon anahtarı | 5 dk'da 20 → 15 dk engel | `GOKVATAN_LIMIT_KEY=20/300/900` |

Engel süresince o kaynaktan giriş ve PIN doğrulama istekleri `429` alır (doğru PIN dahil); personel ekranda
kalan süreyi görür. Engel başlayınca denetim kaydına `LOGIN_RATE_LIMIT` yazılır ve Güvenlik operasyon
merkezinin tehdit analizinde **YÜKSEK** önemde gösterilir. Diğer istasyonlar etkilenmez.

Sayaçlar sunucu sürecinin belleğindedir; sunucu yeniden başlatılınca sıfırlanır. İstasyonlar sunucuya bir ters
vekil (reverse proxy) üzerinden bağlanıyorsa tüm istasyonlar aynı adresten geliyor görünür; bu durumda adres
sınırı yüksek tutulmalı veya vekil sunucuda ayrıca sınır uygulanmalıdır.

### E-posta bildirimi

Merkezi sunucu modunda olay bildirimlerini (acil durum, TCAS RA, hesap kilitlenmesi, EYS bildirimi …) **sunucu**
gönderir:

- İstasyon yalnızca bir *bildirim isteği* (`BILDIRIM_ISTEK`: olay türü, konu, açıklama) gönderir. Alıcıları
  sunucu, bildirim kurallarına ve kendi hesap listesine göre belirler; `BILDIRIM` ve `BILDIRIM_GONDERIM`
  kayıtlarını sunucu yazar. İstasyonlar bu kayıtları yazamaz (yalnızca okuma onayı `BILDIRIM_ONAY` yazabilir),
  böylece sahte bildirim veya sahte "gönderildi" kaydı düşülemez.
- Aynı olayın tekrarı tüm istasyonlar için sunucuda engellenir.
- Onaylanmayan ACİL bildirimleri sunucu dakikada bir denetler ve üst kademe rollerine iletir (istasyon açık
  olmasa bile).
- Bağlantı yokken oluşan bildirim isteği istasyonda kuyruğa alınır; bağlantı gelince gönderilir ve kayıtta
  `offline: true`, `requested_at` ile işaretlenir.
- E-posta sunucusu ayarı *Bildirimler → E-posta sunucusu* sekmesinden (bildirim yönetimi yetkisi) girilir ve
  sunucu bilgisayarındaki `GOKVATAN/config/eposta_sunucusu.json` dosyasına (yalnızca sahibine okunur) yazılır.
  Parola sunucudan istasyonlara geri gönderilmez; deneme iletisini de sunucu gönderir.
- Personel e-posta adresleri kişisel veridir: personel yönetimi yetkisi olmayan personel başkalarının adresini
  maskeli görür (`a***@kurum.gov.tr`), kendi adresini tam görür.

Sunucu bilgisayarı aynı zamanda istasyon olarak kullanılıyorsa sorun yoktur: sunucu süreci istasyon ayarını
hiçbir zaman kullanmaz, kendi veritabanıyla çalışır.

### İstemci denetimi

İstasyon, oturum açarken program sürümünü, program özetini ve kurcalama işaretlerini sunucuya bildirir.

```bash
export GOKVATAN_MIN_CLIENT=5.1.0          # daha eski programla oturum açılamaz
export GOKVATAN_CLIENT_CHECK=report       # report (varsayılan) | enforce | off
export GOKVATAN_CLIENT_DIGESTS=<özet>,…   # ek onaylı özetler (istemcide: python main.py --client-digest)
```

Sunucunun kendi kurulumunun özeti her zaman onaylıdır; sunucu başlarken etkin ayarı yazar. Onaysız veya
değiştirilmiş program `CLIENT_INTEGRITY` olarak kayda geçer ve tehdit analizinde görünür; değiştirilmiş program
için bilgi güvenliği birimine bildirim gider. `enforce` kipinde yalnızca onaylı özetle oturum açılır.
Ayrıntılar, sınırlar ve istasyon bilgisayarlarının işletim sistemi sıkılaştırması (AppLocker / WDAC,
fapolicyd / SELinux / AppArmor, kiosk): **`docs/ISTEMCI_KORUMASI.md`**.

### İstasyon güncellemesi

Sunucu, kendi kurulumundaki istasyon dosyalarını (sunucuyla aynı sürüm) istasyonlara dağıtır. Otomatik
güncellemesi açık istasyonlar (`install-client` betiğinde `-AutoUpdate` / `--auto-update`, sihirbazda
*Merkezi sunucudan otomatik güncelle*) açılışta ve her gece sunucudaki sürümü denetler ve **yalnızca değişen
dosyaları** indirir. Böylece sürüm yükseltmesi şöyle yapılır:

1. Sunucu yeni sürüme yükseltilir (kurulum betiği yeni sürümün klasöründen yeniden çalıştırılır, Docker'da imaj
   yeniden oluşturulur).
2. İstasyonlar ilk denetimde yeni sürümü alır; açık program kapatılıp açıldığında yeni sürüm başlar.
3. Tüm istasyonlar güncellendikten sonra `GOKVATAN_MIN_CLIENT` yükseltilir.

```bash
export GOKVATAN_UPDATE=off                 # dağıtımı kapatır (varsayılan: açık)
```

Uçlar istasyon anahtarı ister: `GET /v2/update/manifest` (dosya listesi: yol, SHA-256, boyut, program özeti) ve
`GET /v2/update/file/<sha256>?gz=1` (dosya, sıkıştırılmış). Dosya yol ile değil özetle istenir; sunucu kodu
(`cockpit_ai/server/`) dağıtılmaz. Sunucu başlarken dağıtım durumunu yazar (`İstasyon güncellemesi: açık: 5.5.0,
96 dosya, …`). İstasyon tarafı ve disk kullanımı: `docs/ISTASYON_KURULUM.md` → *Güncelleme ve disk kullanımı*.

---

## 7. Bağlantı kesildiğinde

İstasyon sunucuya ulaşamadığında operasyon durmaz:

- **Belgeler** (hesap listesi, politika) son bilinen kopyadan okunur; değişiklik yapılamaz.
- **Kayıtlar** istasyonda `gonderilecek.jsonl` kuyruğuna yazılır ve bağlantı gelince sırasıyla gönderilir.
  Sunucu bu kayıtları `offline: true` işaretiyle kabul eder. Kayıt, sunucunun bu istasyonda bu personel için
  açtığı bir oturum sırasında (en çok 7 gün önce) yazıldıysa personel `by` alanına yazılır; yoksa kayıt kaybolmaz ama `claimed_by` ve
  `unverified: true` işaretiyle saklanır. Sunucunun kalıcı olarak reddettiği kayıtlar
  `gonderilemedi.jsonl` dosyasına ayrılır.
- **Çevrimdışı giriş**: yalnızca **bu istasyonda** son N saat içinde çevrimiçi giriş yapmış personel girebilir
  (erişim politikasında *çevrimdışı giriş* satırı, varsayılan 12 saat, 0 = kapalı). İstasyonda PIN özeti değil, yalnızca bu
  amaçla üretilmiş ayrı bir doğrulayıcı tutulur (`cache/cevrimdisi_giris.json`); hatalı denemede yerel
  kilitleme uygulanır. Çevrimdışı giriş ve başarısız denemeler bağlantı gelince denetim kaydına düşer
  (`OFFLINE_AUTH`, doğrulanmamış).
- Üst şeritte durum: *Sunucu: bağlı*, *Sunucu: çevrimdışı — N kayıt bekliyor*, *Sunucu: çevrimdışı oturum*,
  *Sunucu: oturum sonlandırıldı*, *Sunucu: anahtar reddedildi*.

---

## 8. Yetki kuralları (özet)

| Kayıt | Tümünü okuyan | Diğerleri | Yazabilen |
|---|---|---|---|
| Denetim (`audit`) | denetim, kayıt, güvenlik yetkileri | yalnızca kendi kayıtları | oturumdaki personel kendi adına; istasyon `system` / `bridge` |
| Görüşme (`comms`) | `records.comms` | kendi kayıtları | `comms.log` |
| Operasyon (`oplog`) | tüm personel | — | radar, uçuş, emniyet yetkileri |
| Vardiya devri | tüm personel | — | `shift.handover` |
| EYS bildirimi (`sms`) | tüm personel | — | `sms.report`, `sms.manage`; anonim bildirim |
| NOTAM | NOTAM, radar, emniyet yetkileri | okuyamaz | `notam.manage` |

| Belge | Okuma | Yazma |
|---|---|---|
| Hesaplar | oturumdaki personel (PIN özeti olmadan) | yalnızca hesap uçları (`/v2/accounts/...`) |
| Oturumlar | kendi oturumu; `session.revoke` / `admin.users` tümünü | yalnızca oturum uçları |
| Politika | istasyon (giriş ekranı için) | `security.manage` |
| Bildirim kuralları | oturumdaki personel | `notify.manage` |

Ayrıntı: `cockpit_ai/server/rules.py`.

---

## 9. Bilinen sınırlar

- Veritabanı içeriği uygulama düzeyinde şifrelenmez; disk ve yedek şifrelemesi işletim sistemi araçlarıyla
  yapılır (bkz. *Veri şifreleme*).
- Kurulum betikleri her gönderimde otomatik testte gerçek makinelerde denenir (GitHub Actions: Windows Server
  ve Ubuntu 24.04; istasyon, hizmet, oturum açma, kaldırma). Kurumdaki Windows 10/11 istasyonlarında Grup İlkesi,
  vekil sunucu ve virüs koruması farklı davranabilir; ilk dağıtım bir pilot istasyonda denenmelidir.
- İstemci denetimi istemcinin kendi bildirimine dayanır; asıl koruma sunucu yetkisi ve istasyonun işletim
  sistemi sıkılaştırmasıdır (bkz. `docs/ISTEMCI_KORUMASI.md`).
