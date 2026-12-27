# GÖKVATAN — Yol haritası ve çalışma durumu

Bu dosya, birden fazla oturuma yayılan büyük işlerde "nerede kalındı" sorusunun cevabıdır.
Her adım bitince güncellenir ve GitHub'a gönderilir. Yeni bir oturumda önce bu dosya ve
`PROJE_OZETI.md` okunur, sonra "Sıradaki adım" satırından devam edilir.

Çalışma dalı: `claude/modest-hopper-ca0zy5`

---

## Sıradaki adım

**1. aşama tamamlandı (sürüm 5.0).** Sıradaki: **2. aşama — Güvenlik**. Başlamadan önce kullanıcıyla
öncelik sırası konuşulur (önerilen sıra: giriş hız sınırı → e-postanın sunucuya taşınması ve personel
e-postalarının istemciden gizlenmesi → dört göz ilkesi → yedekleme / geri yükleme → istemci koruması).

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

## 2. aşama — Güvenlik (sonra)
- Kritik işlemlerde dört göz ilkesi (rol değişikliği, politika, uçuş planı silme)
- Veritabanı şifreleme, yedekleme / geri yükleme
- E-posta gönderiminin sunucuya taşınması (SMTP parolası yalnızca sunucuda)
- Personel e-posta adreslerinin istemcilere gönderilmemesi (alıcı çözümleme sunucuda)
- İstemci koruması: dosya bütünlüğü (imzalı özet), istemci kimliği, sürüm kontrolü,
  kurcalama belirtileri; kurum için uygulama denetimi kılavuzu (Windows / Linux)
- Giriş denemesi hız sınırı (istasyon bazında)

## 3. aşama — Kurulum ve işletme (sonra)
- Docker / docker-compose (sunucu + PostgreSQL), Windows ve Linux istemci kurulumu
- Sağlık / izleme ekranı, kayıt arşivleme, GitHub Actions ile otomatik test

## 4. aşama — Sertifikasyona hazırlık belgeleri (sonra)
- Gereksinim izlenebilirlik tablosu, mimari belgesi, tehdit modeli, test kapsamı raporu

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
- 28.12.2026 — 1.5 tamam: `docs/SUNUCU_KURULUM.md`, README, CHANGELOG, PROJE_OZETI güncellendi; sürüm 5.0.0.
  4.x sunucusundan geçiş eklendi (`--import-v4`; gerçek 4.6.1 sunucu koduyla oluşturulan veritabanıyla
  denendi: eski istasyon anahtarı ve eski PIN ile giriş, eski kayıtlar zincir bütün). 150 test
  (PostgreSQL ile 171). Zip: `GOKVATAN_v5.0.zip` (depoya eklenmedi).
