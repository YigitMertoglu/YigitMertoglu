# GÖKVATAN — Yol haritası ve çalışma durumu

Bu dosya, birden fazla oturuma yayılan büyük işlerde "nerede kalındı" sorusunun cevabıdır.
Her adım bitince güncellenir ve GitHub'a gönderilir. Yeni bir oturumda önce bu dosya ve
`PROJE_OZETI.md` okunur, sonra "Sıradaki adım" satırından devam edilir.

Çalışma dalı: `claude/modest-hopper-ca0zy5`

---

## Sıradaki adım

**Plan tamamlandı.** Onaylanan 4 aşamalı planın tüm adımları bitti (sürüm 5.3, 28.12.2026). Yeni iş kullanıcıyla
konuşularak seçilir; aday işler `PROJE_OZETI.md` → *Sonraki adım fikirleri* bölümündedir. Zamanlanmış "devam et"
mesajı gelirse yalnızca durum not edilir, yeni aşama başlatılmaz.
(3. aşama 28.12.2026'da tamamlandı, sürüm 5.2. 4. aşamaya, kullanıcının onayladığı 4 aşamalı plan ve "sabaha
kadar devam" talimatı uyarınca geçildi; bu aşama yalnızca belge ve ölçümdür, sertifikasyonun kendisi değildir.
Kapsam sivil havacılıktır. Sıra sabah değiştirilebilir.)

---

## 1. aşama — Merkezi sunucu ve sunucu tarafı yetki (hedef sürüm 5.0)

Sorun: v4.x sunucusu yalnızca bir veri deposudur. PIN doğrulaması, yetki kontrolü ve kaydın
kimin adına yazıldığı istemcide belirlenir. İstasyon anahtarını ele geçiren biri kendini
yönetici yapan bir hesap belgesi yazabilir veya başkası adına kayıt düşebilir.

Hedef: kimlik doğrulama, oturum, yetki ve kayıt sahipliği sunucuda; istemci yalnızca istekte bulunur.

Mimari kararlar:
- Sunucu: FastAPI + uvicorn, veritabanı SQLAlchemy Core üzerinden PostgreSQL (üretim) veya
  SQLite (tek makine / test). İstemci yeni bağımlılık almaz (urllib).
- Alan mantığı (hesaplar, kilitleme, oturumlar, politika, bildirim) yeniden yazılmaz: mevcut
  `cockpit_ai` sınıfları sunucuda, veritabanı deposuyla çalışır (`store.use_store` bağlam
  değişkeni, `policy.this_station` sunucudaki istasyon adını verir).
- Kimlik: istasyon anahtarı (X-Station-Key) + kullanıcı jetonu (Authorization: Bearer).
  Jeton sunucuda yalnızca SHA-256 özetiyle tutulur, istasyona ve oturuma bağlıdır.
- Rol her istekte sunucudaki hesaptan okunur: rol değişikliği ve hesap askısı anında geçerli.
- Kayıt sahipliği: sunucu her kayda doğrulanmış kullanıcıyı (`by`) ve istasyonu ekler.
  Başkası adına kayıt reddedilir. İstisnalar: `system`, `bridge`, anonim emniyet bildirimi.
- Çevrimdışı: kuyruğa alınan kayıtlar sonradan gönderilir; jeton doğrulanamazsa kayıt
  `unverified` işaretiyle kabul edilir (kayıt kaybolmaz, ama doğrulanmış sayılmaz).
- Çevrimdışı giriş: istemcide PIN özeti tutulmaz. Yalnızca bu istasyonda son N saatte çevrimiçi
  giriş yapmış personel için yerel doğrulayıcı (politika: `offline_login_hours`).

Adımlar:
- [x] 1.1 Sunucu çekirdeği: veritabanı katmanı, FastAPI uygulaması, istasyon anahtarı,
      belge / kayıt uçları (v2), komut satırı, testler (SQLite + PostgreSQL)
- [x] 1.2 Sunucu tarafı kimlik doğrulama: giriş, PIN doğrulama, jeton, oturum aç / kapat /
      yokla / sonlandır, hesap işlemleri uçları; istemci tarafı uyarlaması
- [x] 1.3 Sunucu tarafı yetki: belge ve kayıt okuma / yazma kuralları, kayıt sahipliği,
      hesap bilgisinin temizlenmesi (PIN özeti istemciye gitmez), çevrimdışı kuyruk ve giriş
- [x] 1.4 Arayüz: istasyon ayarları, ilk kurulum (sunucu modunda), hata mesajları,
      iki istasyonla uçtan uca ekran testi
- [x] 1.5 Belgeler (SUNUCU_KURULUM.md, README, CHANGELOG, PROJE_OZETI), sürüm 5.0, zip

## 2. aşama — Güvenlik (hedef sürüm 5.1)

Adımlar:
- [x] 2.1 Giriş hız sınırı: istasyon / ağ adresi başına hatalı PIN, ağ adresi başına geçersiz istasyon anahtarı
- [x] 2.2 E-posta bildirimleri sunucudan gönderilir (SMTP ayarı ve parolası yalnızca sunucuda); personel
      e-posta adresleri istemciye yalnızca yetkiliye / kendisine gider
- [x] 2.3 Dört göz ilkesi: rol değişikliği, güvenlik politikası, hesap silme ikinci yetkilinin onayıyla
- [x] 2.4 Yedekleme / geri yükleme komutu ve zincir denetimi; veritabanı şifreleme rehberi
- [x] 2.5 İstemci koruması: sunucuda en düşük istemci sürümü, istemci bütünlük özeti bildirimi,
      kurcalama işaretleri; AppLocker / WDAC / SELinux rehberi (çekirdek sürücüsü yok)
- [x] 2.6 Belgeler, sürüm 5.1, zip

## 3. aşama — Kurulum ve işletme (hedef sürüm 5.2)

Adımlar:
- [x] 3.1 Docker imajı ve docker-compose (sunucu + PostgreSQL), sağlık denetimi, kurulum belgesi
- [x] 3.2 Hizmet ve istemci kurulumu: systemd, Windows hizmeti, Linux / Windows istemci kurulum betikleri
- [x] 3.3 Sunucu durumu ekranı: veritabanı, kayıt zincirleri, istasyonlar, oturumlar, son yedek, hız sınırı
- [x] 3.4 GitHub Actions ile otomatik test (Linux + PostgreSQL, Windows), Docker derleme denetimi
- [x] 3.5 Belgeler, sürüm 5.2, zip
- Kayıt arşivleme (eski kayıtların zincir kanıtıyla dışa aktarılması) bu aşamanın dışında bırakıldı: kayıt
  silmek zincir doğrulamasını değiştirir, ayrı tasarım gerektirir.

## 4. aşama — Sertifikasyona hazırlık belgeleri (hedef sürüm 5.3)

Sertifikasyonun kendisi (kurum / otorite denetimi) bu projenin dışındadır; bu aşama denetçinin isteyeceği
belgeleri ve ölçümleri hazırlar. Kapsam sivil havacılık yazılımıdır.

Adımlar:
- [x] 4.1 Mimari belgesi: bileşenler, veri akışı, güven sınırları, kurulum görünümleri
- [x] 4.2 Tehdit modeli (STRIDE): güven sınırı başına tehditler, karşı önlemler (kod + test), kalan riskler
- [x] 4.3 Gereksinim izlenebilirlik tablosu: gereksinim → kod → test; tablodaki testlerin varlığı otomatik
      testte denetlenir
- [x] 4.4 Test kapsamı raporu: coverage ölçümü otomatik testte, paket bazında rapor, kapsanmayan kritik yollar
- [x] 4.5 Belgeler, sürüm 5.3, zip

---

## Çalışma günlüğü

- 27.12.2026 — Yol haritası oluşturuldu; 1. aşamaya başlandı.
- 27.12.2026 — 1.1–1.3 tamam: `cockpit_ai/server/` (db, app, rules, cli), istemci `RemoteStore` v2,
  hesap / oturum deposunun sunucu modu, çevrimdışı giriş doğrulayıcısı. `tests/test_server.py`
  22 test × (SQLite, PostgreSQL). Tüm takım 149 test geçiyor. PostgreSQL testleri için:
  `GOKVATAN_TEST_PG=postgresql://kullanici:parola@127.0.0.1:5432/veritabani`.
- 27.12.2026 — 1.4 tamam: istasyon ayarı v2 durum ucunu kullanıyor, durum şeridi oturum sonlandırma ve
  çevrimdışı oturumu gösteriyor, sol alt bilgi sunucudaki istasyon adını gösteriyor. Komut satırından
  başlatılmış gerçek sunucu + iki istasyonla ekran testi: ilk kurulum, personel ekleme, güvenlik merkezi,
  kilit / kilit açma, başka istasyondan oturum sonlandırma (uyarı + giriş ekranı), çevrimdışı görüşme
  kaydı ve geri gelince gönderim (`offline: true`, `by`, `station` sunucuda), zincir bütün. Yönetim
  paneli sunucu modunda açılıyor. HTTPS: kendi imzalı sertifika ile kök sertifikasız bağlantı
  reddediliyor, kök sertifikayla giriş çalışıyor. Yerel mod ekran testi (v4.6) hatasız.
- 27.12.2026 — 1.5 tamam: `docs/SUNUCU_KURULUM.md`, README, CHANGELOG, PROJE_OZETI güncellendi; sürüm 5.0.0.
  4.x sunucusundan geçiş eklendi (`--import-v4`; gerçek 4.6.1 sunucu koduyla oluşturulan veritabanıyla
  denendi: eski istasyon anahtarı ve eski PIN ile giriş, eski kayıtlar zincir bütün). 150 test
  (PostgreSQL ile 171). Zip: `GOKVATAN_v5.0.zip` (depoya eklenmedi).
- 27.12.2026 — 2. aşamaya geçildi (kullanıcının "sabaha kadar devam" talimatıyla). 2.1 giriş hız sınırı tamam:
  `cockpit_ai/server/limits.py`, `LOGIN_RATE_LIMIT` denetim olayı ve tehdit bulgusu, 3 test (toplam 153).
- 27.12.2026 — 2.2 tamam: bildirim isteği (`BILDIRIM_ISTEK`) sunucuda işleniyor, SMTP ayarı ve parolası yalnızca
  sunucuda, üst kademeye iletme sunucu döngüsünde, e-postalar maskeli. Ekran testinde bulunan hata giderildi:
  sunucu bilgisayarı istasyon olarak da ayarlıysa SMTP ucu kendine istek atıyordu (`set_process_store`).
  159 test (PostgreSQL ile 185).
- 27.12.2026 — 2.3 tamam: politika `four_eyes`, `AccountStore.check_cosign`, `SecurityPolicy.check_change`,
  sunucuda 428 `cosign`, arayüzde `CosignDialog` / `run_with_cosign`. Ekran testinde eski bir Tk hatası bulundu
  ve giderildi (giriş / kilit penceresi kendi zamanlayıcısında kapanıyordu). 164 test (PostgreSQL ile 191).
- 27.12.2026 — 2.4 tamam: `cockpit_ai/server/backup.py`, `--backup / --check-backup / --restore`, SQLite ↔
  PostgreSQL geçişi denendi, şifreleme rehberi. 167 test (PostgreSQL ile 195).
- 27.12.2026 — 2.5 tamam: `cockpit_ai/client_guard.py`, `cockpit_ai/server/clientcheck.py`, girişte sürüm /
  özet / işaret denetimi, `--client-digest`, *İstemci koruması* bölümü, `docs/ISTEMCI_KORUMASI.md`.
  174 test (PostgreSQL ile 202).
- 27.12.2026 — 2.6 tamam: sürüm 5.1.0; CHANGELOG (güncelleme notuyla), PROJE_OZETI, README, kurulum belgeleri.
  Gerçek sunucu komutuyla uçtan uca ekran testi (`enforce` kipi, en düşük sürüm 5.1.0): 0 hata; sunucu
  çalışırken yedek + boş veritabanına geri yükleme + zincir denetimi; hız sınırı. 5.0 tarihi 27.12 olarak
  düzeltildi. 2. aşama bitti.
- 27.12.2026 — 3. aşamaya geçildi. 3.1 tamam: `Dockerfile` (python:3.12-slim, uid 10001, salt okunur program,
  kurumsal kök sertifika için derleme gizlisi), `docker-compose.yml` (PostgreSQL 16, sağlık bağımlılığı, salt okunur
  kök dosya sistemi, yetkiler kaldırıldı), `.env.example`; `/v2/health` veritabanını yokluyor (503),
  `--healthcheck`. Gerçek Docker ile denendi: derleme, iki konteyner sağlıklı, konteynerden istasyon + yönetici,
  istemciden giriş (`enforce` kipinde), hesap, kayıt zinciri, yedek + dışarıda denetim, HTTPS, yeniden oluşturma
  sonrası veriler kalıcı. 175 test (PostgreSQL ile 204).
- 27.12.2026 — 3.2 tamam: `deploy/linux` (install-client.sh, install-server.sh, gokvatan-server.service),
  `deploy/windows` (install-client.ps1, install-server.ps1; UTF-8 BOM + CRLF), bilgisayar geneli istasyon ayarı,
  `--env-file`, `docs/ISTASYON_KURULUM.md`. Ubuntu 24.04 konteynerinde gerçek kurulum (istemci + sunucu, TLS,
  istasyon / yönetici, sağlık denetimi, özet eşitliği), `systemd-analyze verify` temiz, PowerShell ayrıştırıcısı
  temiz. Windows'ta çalıştırma 3.4'te CI ile. 178 test (PostgreSQL ile 207).
- 27.12.2026 — 3.3 tamam: `server/status.py` (collect / render / warnings), `/v2/admin/status`, `--status`,
  güvenlik merkezinde *Sunucu durumu* sekmesi (yalnızca sunucu modunda), hız sınırı engellerinin listesi,
  `RemoteStore.call(timeout=…)`. Ekran testi: gerçek sunucuya bağlı istemcide 0 hata. 180 test (PostgreSQL ile 210).
- 27.12.2026 — 3.4 tamam: `.github/workflows/test.yml` (Linux 3 Python sürümü + PostgreSQL, pyflakes; Windows
  testler + istasyon / NSSM hizmeti kurulumu, oturum, durdurma, kaldırma; Linux systemd kurulumu; program özeti
  Windows = Linux; docker compose). Otomatik testin bulduğu 6 hata giderildi (CHANGELOG 5.2). Son çalışma tüm
  işlerde başarılı. Actions sonuçları ve iş günlükleri bu oturumdan `gh api` ile okunabiliyor.
- 28.12.2026 — 3.5 tamam: sürüm 5.2.0; CHANGELOG (güncelleme notu), PROJE_OZETI, README, ISTEMCI_KORUMASI.
  182 test (PostgreSQL ile 211). Zip: `GOKVATAN_v5.2.zip` (depoya eklenmedi). 3. aşama tamamlandı.
- 28.12.2026 — 4.1 tamam: `docs/MIMARI.md` (bileşenler, veri modeli ve şema, oturum / kayıt / çevrimdışı / dört
  göz / bildirim akışları, güven sınırları G1–G7, yapılandırma, kurulum görünümleri, ölçek sınırı, dış
  bağımlılıklar). Akışlar kodla karşılaştırılarak yazıldı (uç sayısı, giriş sırası, şema).
- 28.12.2026 — 4.2 tamam: `docs/TEHDIT_MODELI.md` (STRIDE, 40'a yakın tehdit, test başvurulu). Çalışma sırasında
  iki güvenlik hatası bulundu ve giderildi: oturuma bağlanmamış jetonun süresiz geçerli olması, parçalı
  aktarımla gövde sınırının atlanması (kimlik doğrulamasız bellek tüketme). Her ikisi için önce hatayı gösteren
  test yazıldı. Belge çakışması testi eklendi. 184 test (PostgreSQL ile 217).
- 28.12.2026 — 4.3 tamam: `docs/IZLENEBILIRLIK.md` (67 gereksinim, 185 doğrulama başvurusu; her test bir
  gereksinime bağlı) ve `tests/test_traceability.py` (3 denetim; yanlış başvuru, eksik dosya, yinelenen numara
  ve bağlanmamış test durumlarında başarısız olduğu elle denendi).
- 28.12.2026 — 4.4 tamam: `docs/TEST_KAPSAMI.md`, `.github/scripts/kapsam_raporu.py`, otomatik testte kapsam
  ölçümü (grup başına alt sınır, iş özeti, `test-kapsami` çıktısı). Arayüz duman testleri depoya alındı
  (`tests/test_gui.py`, sanal ekranda, kendi süreçlerinde). Kapsam incelemesinde test edilmemiş bulunan yollar
  için 8 test eklendi (divert sıralamasında meydan havası, sunucu jetonunun yeniden kullanımı, kilit açma / PIN
  sıfırlama / oturum iptali, çevrimdışı kuyrukta başka personel adına yazım, sunucu komut satırı, köprü girdi
  denetimi, tek sürüm kaynağı). Alt paketlerdeki eski `4.0.0` sürüm dizeleri kaldırıldı. Arayüz dışındaki kod
  %86, arayüz %60, tümü %75.
- 28.12.2026 — 4.5 tamam: sürüm 5.3.0; CHANGELOG (güncelleme notuyla), PROJE_OZETI, README, MIMARI. 199 test
  (PostgreSQL ile 234; 3'ü arayüz testi). Zip: `GOKVATAN_v5.3.zip` (depoya eklenmedi). 4. aşama ve onaylanan
  4 aşamalı plan tamamlandı.
- 28.12.2026 — 5.3.1: QC bulguları A-1, A-2 ve bağlantı dönüşünde sayfa yenileme giderildi.
- 28.12.2026 — 5.4: kullanıcının seçimiyle "gerçek trafik verisi" (QC K-1 araçları). `avionics/adsb.py`,
  `gokvatan/traffic.py`, `OpsEngine` canlı kipi, *Trafik kaynağı* penceresi, `gokvatan/surveillance_check.py`;
  `tests/test_adsb.py` (23 test) ve 1 arayüz testi. Gerçek antenle deneme yapılamadı. Aday sonraki iş: kurumun
  onaylı gözetim verisi (ASTERIX CAT021 / CAT062) — resmi şartname ve örnek veri gerektirir.
- 28.12.2026 — 5.5 tamam (kullanıcı isteği: "kurulum kısmı olsun, ileri ileri son; her güncellemede yer
  kaplamasın"): `gokvatan/kurulum/` (motor, kaynak, komut satırı, sihirbaz), `cockpit_ai/server/updates.py` ve
  `/v2/update/*` uçları, kurulum betikleri sürümlü yerleşime geçti (zamanlanmış görev / systemd zamanlayıcısı,
  Windows Uygulamalar kaydı), `KURULUM.cmd`, `kurulum.sh`, uygulamada güncelleme bildirimi. Tehdit modeli G9,
  KUR-08 … KUR-15. Sihirbaz ekranları sanal ekranda denetlendi; Windows'ta sihirbaz penceresi elle denenmedi.
- 28.12.2026 — 5.5 Windows kurulum programı (kullanıcı isteği: "exe bir dosya indirirsin ya, o şekilde; hep
  Visual Studio'dan denemeyeyim"): `GOKVATAN-Kurulum-<sürüm>.exe` (Inno Setup 6.7.3), Python ve paketler içinde,
  internetsiz kurulum; `deploy/windows/gokvatan.iss`, `exe_hazirla.py`, `build-exe.ps1`; `install-client.ps1`
  `-Wheels`; CI işi *Windows · kurulum programı (exe)* ve taslak sürüm. KUR-16, `tests/test_exe.py`. Pencereler
  Wine altında denetlendi; gerçek Windows'ta pencere elle denenmedi (CI sessiz kurulumu dener). Exe imzasızdır:
  kurumsal dağıtımda kod imzalama sertifikası gerekir.
- 31.12.2026 — 5.6 uçuş tarifesi (kullanıcı isteği: gerçek havalimanı sistemlerine bağlanma, 2. adım):
  `gokvatan/schedule.py`, `ui/schedule.py`, OP-14 … OP-17, `tests/test_schedule.py`. Gerçek bir AODB çıktısıyla
  denenmedi. Sonraki adımlar: gerçek ADS-B alıcısıyla saha denemesi, ASTERIX okuma.
