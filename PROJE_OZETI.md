# GÖKVATAN — Proje özeti (yeni sohbet için)

Bu belge, projeyi hiç görmemiş birine (veya yeni bir yapay zekâ sohbetine) GÖKVATAN'ı tek seferde anlatmak için
yazılmıştır. Yeni sohbete başlarken bu dosyanın tamamını yapıştırmanız yeterlidir. Ayrıntılı sürüm geçmişi
`CHANGELOG.md`, kullanım kılavuzu `README.md` dosyasındadır.

---

## 1. Proje nedir?

**GÖKVATAN — Uçuş Operasyon ve Emniyet Karar Destek Sistemi**, bir havalimanında veya uçuş harekât merkezinde
çalışan personelin kullanacağı bir masaüstü uygulamasıdır. Türkiye hava sahasındaki yolcu, kargo, askerî ve genel
havacılık uçuşlarını ATC tarzı bir radar ekranında izler; çarpışma riski, yakıt, kısıtlı saha, hava durumu, kuş
çarpması, ekip yorgunluğu ve motor sağlığı için uyarı ve karar desteği verir. Personel sicil numarası ve PIN ile
girer; herkes yalnızca rolünün izin verdiği modülleri görür. Tüm önemli işlemler kurcalanmaya dayanıklı (hash
zincirli) kayıtlara yazılır.

Uygulama eğitim ve karar destek amaçlıdır; nihai karar yetkili personelindir.

**Ekip**: Yazılım Ekibi Lideri Yiğit MERTOĞLU · Yazılım Ekibi Yiğit MERTOĞLU, Rüzgar ŞENTABAKLAR, Hüseyin AKKOÇ ·
Proje Koordinatörü Ayşen Mercan DUYAR · Tanıtım ve Sunum Mete KARACA.

**Depo**: GitHub `YigitMertoglu/YigitMertoglu`, çalışma dalı `claude/modest-hopper-ca0zy5`. Güncel sürüm **5.5**. Geliştirme yol haritası ve kalınan adım: `docs/YOL_HARITASI.md`.

## 2. Nereden nereye geldi?

- **v3.3** (ekibin orijinal sürümü): tek dosyalık `main.py`, görsel radar, rota için kara yolu servisi (OSRM),
  eksik `cockpit_ai` paketi, birkaç arayüz hatası.
- **v4.0**: test edilmiş havacılık hesap çekirdeği `avionics/` ve güvenli erişim katmanı `cockpit_ai/` yazıldı;
  proje VS Code projesine dönüştürüldü.
- **v4.1**: "yapay zekâ ile yapılmış" görüntüsü tamamen kaldırıldı; gerçek operasyon konsollarına benzeyen sade,
  koyu gri, ciddi bir arayüz ve çevrimdışı vektör harita yapıldı; kod `gokvatan/` paketine bölündü.
- **v4.2**: rol tabanlı modüller, Genel bakış, Kayıt merkezi, Güvenlik operasyon merkezi, oturum güvenliği.
- **v4.3**: birden fazla istasyonun ortak çalıştığı **merkezi sunucu** ve PIN onaylı **vardiya devir teslimi**.
- **v4.4**: kritik olaylarda **e-posta bildirimi** (SMS yerine; ücret / anlaşma gerektirmediği için), onay takibi
  ve onaylanmayan bildirimin üst kademeye iletilmesi.
- **v4.5**: ICAO Annex 19 / Doc 9859'a dayalı **Emniyet Yönetim Sistemi**: (anonim) olay bildirimi, 5x5 risk
  matrisi, düzeltici faaliyet takibi, kapanış kuralları, emniyet performans göstergeleri ve PDF raporlar;
  yeni **Emniyet Yöneticisi** rolü.
- **v4.6**: **NOTAM içe aktarma** (AIS'in yayımladığı NOTAM'lar; haritaya, divert hesabına, uyarılara, uçuş
  brifingine ve vardiya devrine yansır) ve **otomatik yazdırma** (her PDF önce ağ, yoksa USB yazıcıya; ikisi de
  yoksa kaydedilir ve uygulama içinde bildirilir).
- **v4.6.1**: Quinta Software açılış animasyonu (tıklama / tuşla geçilir, yönetici kapatabilir) ve logo.
- **v5.0**: Merkezi sunucu yeniden yazıldı (FastAPI + PostgreSQL). PIN doğrulama, oturum, yetki ve kaydın kimin
  adına yazıldığı sunucuda denetlenir; istemciye PIN özeti gitmez; çevrimdışı giriş istasyona ve süreye bağlı.
- **v5.1**: Güvenlik. Giriş hız sınırı (istasyon / ağ adresi / istasyon anahtarı başına), e-posta bildirimi
  sunucuda (SMTP parolası yalnızca sunucuda, personel e-postaları maskeli), dört göz ilkesi (rol değişikliği,
  hesap silme, politika değişikliği ikinci yetkilinin onayıyla), sunucu yedeği (`--backup / --restore`,
  SQLite → PostgreSQL geçişi), istemci denetimi (en düşük sürüm, program özeti, kurcalama işaretleri; çekirdek
  sürücüsü yok, işletim sistemi sıkılaştırma rehberi).
- **v5.2**: Kurulum ve işletme. Docker imajı ve docker compose (sunucu + PostgreSQL); Linux (systemd) ve Windows
  (NSSM hizmeti) sunucu kurulum betikleri; Linux ve Windows istasyon kurulum betikleri (salt okunur program,
  bilgisayar geneli istasyon ayarı); güvenlik merkezinde *Sunucu durumu* sekmesi ve `--status`; GitHub Actions
  ile her gönderimde Linux, Windows ve Docker üzerinde otomatik test (kurulum betikleri gerçek makinelerde
  kurulup kaldırılır).
- **v5.3**: Sertifikasyona hazırlık belgeleri. Mimari (`docs/MIMARI.md`), STRIDE tehdit modeli
  (`docs/TEHDIT_MODELI.md`), gereksinim → kod → test izlenebilirlik tablosu (`docs/IZLENEBILIRLIK.md`, otomatik
  denetimli), test kapsamı raporu (`docs/TEST_KAPSAMI.md`, her gönderimde ölçülür), arayüz duman testleri. Bu
  çalışmada iki güvenlik hatası bulunup giderildi (oturuma bağlanmamış jetonun süresiz geçerli olması, parçalı
  aktarımla gövde sınırının atlanması).
- **v5.3.1**: QC raporundaki bulguların düzeltmesi. Sunucu bağlantısı dönünce açık sayfa kendiliğinden yeniden
  okunur; 1366×768 ekranda konsolun işlem düğmeleri görünür (A-1); harita veri blokları çakışmasız yerleşir ve
  operatör tarafından sürüklenebilir (A-2).
- **v5.4**: Gerçek trafik verisi. Trafik kaynağı simülasyon, ADS-B alıcısı (SBS-1 TCP 30003 veya aircraft.json)
  ya da kayıttan oynatma olabilir (*Dosya → Trafik kaynağı*, yönetici / siber güvenlik; bilgisayar geneli
  `trafik.json` ile kilitlenebilir). `avionics/adsb.py` ayrıştırma ve iz birleştirme (makullük denetimi, son
  konum, iz sınırı); `gokvatan/traffic.py` alıcı bağlantısı, kayıt, oynatma; `OpsEngine` canlı kipte planlarla
  çağrı işaretinden eşleştirir ve STCA, saha, NOTAM, acil durum kodu (7500/7600/7700), **GÖZETİM VERİSİ YOK**
  uyarıları üretir; `python -m gokvatan.surveillance_check` kayıt doğrulama raporu (QC K-1 aracı). Gerçek antenle
  deneme yapılmadı; testler yerel sunucu ve kayıtlarla.
- **v5.6**: Uçuş tarifesi (`gokvatan/schedule.py`, `ui/schedule.py`): CSV / JSON dosya veya HTTP servisinden otomatik;
  `DataMgr.flights` = elle girilen planlar + tarife uçuşları (açıkken yerleşik örnekler gizlenir), istasyon işlemleri
  `tarife_islemleri.json`; gözetim yoksa konum `OpsEngine.est` ile tahmini, emniyet taramasına girmez.
- **v5.5**: Kurulum sihirbazı ve fark güncellemesi. `KURULUM.cmd` (Windows) / `kurulum.sh` (Linux) İleri / Geri /
  Son sihirbazını açar (istasyon veya merkezi sunucu; klasör, bağlantı, otomatik güncelleme, özet, ilerleme,
  sonuç). Program `surumler/<sürüm>/` altında; `guncel.json` etkin sürümü, `baslat.pyw` başlatıcıyı tutar.
  Güncellemede yalnızca SHA-256 özeti değişen dosyalar alınır, değişmeyenler sabit bağlantıyla paylaşılır,
  etkin + bir önceki sürüm saklanır; hazırlama ayrı klasörde, tam doğrulama, atomik etkinleştirme, geri alma.
  Merkezi sunucu kendi istasyon dosyalarını dağıtır (`/v2/update/*`); istasyonlar zamanlanmış görev / systemd
  zamanlayıcısıyla sunucudan güncellenir. Windows Uygulamalar listesi kaydı ve Kaldır. Windows için tek dosyalık
  kurulum programı `GOKVATAN-Kurulum-<sürüm>.exe` (Inno Setup; Python, Tkinter ve paketler içinde, internetsiz
  kurulum; yeni sürümün exe'si yalnızca değişen dosyaları yazar); her gönderimde Windows'ta derlenip kurulur,
  güncellenir, kaldırılır ve taslak sürüm olarak GitHub Releases'a yüklenir.

## 3. Teknoloji

- **Python 3.11+**, arayüz **Tkinter / ttk** (clam teması üzerine kendi koyu gri temamız, `gokvatan/ui/theme.py`).
- PDF için **reportlab** (DejaVu Sans ile Türkçe karakter), görüntü için **pillow**; ses opsiyonel.
- Merkezi sunucu: **FastAPI** + **Uvicorn** + **SQLAlchemy Core**; veritabanı **PostgreSQL** (psycopg 3) veya
  SQLite (WAL). Sunucu paketleri yalnızca sunucu bilgisayarında gerekir (`requirements-server.txt`); istemci
  sunucuyla standart kütüphane (`urllib`) üzerinden konuşur.
- E-posta bildirimi standart kütüphane `smtplib` ile kurumun kendi e-posta sunucusu üzerinden gönderilir.
- `avionics/` paketi yalnızca standart kütüphane kullanır ve arayüzden bağımsızdır.
- Testler **pytest** (199 test; `GOKVATAN_TEST_PG` ile sunucu testleri PostgreSQL'de de çalışır, 234). Arayüz
  duman testleri (`tests/test_gui.py`) ekran ister ve kendi süreçlerinde çalışır:
  `GOKVATAN_GUI_TESTS=1 xvfb-run -a python -m pytest tests/test_gui.py`.
  **GitHub Actions** (`.github/workflows/test.yml`) her gönderimde Linux (3.11 / 3.12 / 3.13 + PostgreSQL; 3.12'de
  arayüz testleri ve kapsam ölçümü), Windows (testler + kurulum betikleri), Linux systemd kurulumu ve docker
  compose işlerini çalıştırır.
- Dış veri: Natural Earth (harita, çevrimdışı gömülü), aviationweather.gov (METAR),
  Open-Meteo (yüksek irtifa rüzgarı); internet yoksa uygulama bunlar olmadan çalışır.

## 4. Klasör yapısı

```
main.py                 Uygulamayı başlatır (python main.py; --istasyon ile bağlantı ayarı)
gokvatan_server.py      Merkezi sunucu
admin_app.py            Personel yönetimi (arayüz + komut satırı)
cockpit_bridge.py       Localhost köprüsü (EFB / tablet için token korumalı REST API)
avionics/               Havacılık hesap çekirdeği
  conflict.py           STCA + TCAS-II (CPA, tau, TA/RA, koordineli manevra)
  fuel.py               ICAO Annex 6 yakıt planı, MINIMUM / MAYDAY FUEL
  routing.py            A* havacılık rotası (NOTAM tamponu, kuş koridoru, rüzgar)
  airspace.py           Kısıtlı sahalar (dikey limit, aktiflik saati, segment ihlali)
  diversion.py          Acil durum meydan sıralaması
  weather.py            METAR çözümleme, pist rüzgarı, yoğunluk irtifası
  birdstrike.py, fatigue.py (EASA FTL), health.py (motor trend), sim.py (kinematik simülasyon), airports.py, geo.py
cockpit_ai/             Erişim, güvenlik ve veri katmanı
  store.py              Veri deposu: LocalStore (dosya) / RemoteStore (sunucu, çevrimdışı kuyruk)
  server/               Merkezi sunucu: db (ServerDB, ServerStore), app (FastAPI v2 uçları),
                        rules (yetki kuralları), cli (komut satırı), limits (giriş hız sınırı),
                        backup (yedek / geri yükleme), clientcheck (istemci denetimi),
                        status (sunucu durumu), ServerThread (testler için)
  client_guard.py       İstemci sürümü, program özeti, kurcalama işaretleri (sunucuya girişte bildirilir)
  notify.py             E-posta olay bildirimi: kurallar, SMTP, tekrar engelleme, onay, üst kademeye iletme
  permissions.py        İzinler (PERMISSIONS) ve roller (ROLES)
  accounts.py           Hesaplar, PBKDF2 PIN, kilitlenme, PIN ömrü, çevrimdışı doğrulama
  audit.py              Hash zincirli denetim kaydı
  policy.py             Erişim politikası (deneme sınırı, kilit, ekran kilidi, oturum süresi, istasyonlar)
  sessions.py           Açık oturumlar, heartbeat, uzaktan sonlandırma
  comms.py              Hash zincirli görüşme kaydı
  firewall.py, bridge.py  Köprü güvenlik duvarı ve localhost köprüsü
  integrity.py          Program dosyalarının SHA-256 taban çizgisi
  threats.py            Denetim kaydından tehdit bulguları
  engine.py             Operasyon asistanı (deterministik + isteğe bağlı yerel Ollama)
  ui.py, admin_gui.py, admin.py   Giriş ekranı, kilit ekranı, PIN değişikliği, personel paneli
gokvatan/               Uygulama
  config.py             Dizinler, kategoriler, kısıtlı sahalar, başlangıç verileri
  models.py             Flight, DataMgr, OperationLog (operasyon kaydı)
  ops.py                OpsEngine: simülasyon + trafik / yakıt / saha izleme (arayüzsüz)
  handover.py           Vardiya devri: durum özeti, PIN onayı, PDF tutanak
  sms.py                Emniyet Yönetim Sistemi (olay → risk → faaliyet → kapanış, SPI, PDF)
  notam.py              NOTAM çözümleme, içe aktarma (yapıştır / dosya / gelen klasörü), saha + kapanış yansıması
  printing.py           Otomatik yazdırma (ağ → USB → kaydet), yazıcı bulma (Windows / CUPS)
  intro.py              Açılış animasyonu (assets/intro.webp + intro.wav), ayar: config/acilis.json
  kurulum/              motor (sürümlü kurulum, fark güncellemesi), kaynak (klasör / sunucu), sihirbaz (Tk),
                        __main__ (komut satırı: python -m gokvatan.kurulum)
  marka.py              GÖKVATAN logosu ve simgesi (kaynak SVG'ler: docs/marka/)
  assets/               GÖKVATAN logosu ve simgesi; animasyon, ses ve Quinta Software logosu
  reporting.py          PDF uçuş operasyon raporu, yazdırma
  passenger.py          SHY-YOLCU yolcu hakları; mapdata.py çevrimdışı harita; sound.py uyarı tonu
  ui/                   theme, mainwindow (kabuk + konsol), overview, scope (harita), records, security,
                        handover, station, notifications, sms, notam, printing, dialogs, safety
tests/                  pytest testleri (test_avionics, test_cockpit_ai, test_gokvatan, test_security,
                        test_server, test_handover, test_notify, test_sms, test_notam, test_printing,
                        test_foureyes, test_backup, test_client_guard, test_intro, test_gui (arayüz),
                        test_traceability (belge başvuruları), test_adsb, test_kurulum, test_exe)
KURULUM.cmd, kurulum.sh Kurulum sihirbazını açar (kurulum.pyw); Windows tarafı deploy/windows/sihirbaz.ps1
deploy/linux/           install-client.sh (/opt/gokvatan), install-server.sh (/opt/gokvatan-sunucu,
                        gokvatan-sunucu yönetim komutu), gokvatan-server.service (sıkılaştırılmış systemd)
deploy/windows/         install-client.ps1 (Program Files\GOKVATAN), install-server.ps1 (NSSM hizmeti,
                        LOCAL SERVICE, gokvatan-sunucu.cmd); UTF-8 BOM + CRLF; gokvatan.iss (kurulum
                        programı, Inno Setup), exe_hazirla.py (exe içeriği), build-exe.ps1 (exe derleme)
Dockerfile, docker-compose.yml, .env.example   Sunucu imajı ve sunucu + PostgreSQL
.github/workflows/      test.yml (otomatik test); .github/scripts/ kurulum denetim betikleri, kapsam_raporu.py
docs/                   SUNUCU_KURULUM, ISTASYON_KURULUM, ISTEMCI_KORUMASI, YOL_HARITASI; sertifikasyona
                        hazırlık: MIMARI, TEHDIT_MODELI, IZLENEBILIRLIK, TEST_KAPSAMI
.vscode/                Çalıştırma / hata ayıklama / görev / test ayarları
```

## 5. Roller ve modüller

Roller: **Sistem Yöneticisi** (admin, tüm yetkiler), **Uçuş Harekât Uzmanı** (ops), **Kaptan Pilot** (captain),
**Hava Trafik Kontrolörü** (atc), **Teknik Ekip** (technical), **Yer Hizmetleri** (ground),
**Siber Güvenlik** (cybersecurity), **Emniyet Yöneticisi** (safety). İzinler `cockpit_ai/permissions.py` içindedir; arayüz modül görünürlüğünü,
çekirdek ise işlemin kendisini (`require`) denetler.

Modüller (sol gezinme çubuğu):
- **Genel bakış** — role göre göstergeler, modül kartları, son olaylar. Yönetici girişte buraya düşer.
- **Operasyon konsolu** — radar, trafik listesi, seçili uçuş, aktif uyarılar, operasyon kaydı (atc, captain, ops, admin).
- **Emniyet merkezi** — yakıt planı, METAR, divert, TCAS / STCA, kuş riski, FTL.
- **Teknik ve bakım**, **Yer hizmetleri** — motor izleme; yolcu hakları ve rötar.
- **NOTAM** — AIS'in yayımladığı NOTAM'ların içe aktarılması (yapıştır, dosya, `notam_gelen` klasörü), listesi,
  elle iptal, uçuş brifingi (PDF). Saha NOTAM'ları `config.ZONES` listesine eklenir (`notam.apply()`), kapanışlar
  divert hesabına (`notam.apply_closures`) ve uyarılara (`flight_warnings`) yansır. Kayıt: hash zincirli `notam`.
- **Emniyet yönetim sistemi** — herkes olay bildirir (isteğe bağlı anonim: kayda kimlik / rol / istasyon
  yazılmaz) ve kendisine atanan faaliyetleri tamamlar; Emniyet Yöneticisi ICAO 5x5 matrisiyle risk değerlendirir,
  faaliyet atar, artık riski değerlendirip kapatır; göstergeler (SPI), risk ısı haritası, PDF raporlar. Kayıtlar
  `sms` günlüğünde olay kaynaklıdır (EYS_BILDIRIM, EYS_DEGERLENDIRME, EYS_FAALIYET, EYS_FAALIYET_DURUM, EYS_NOT,
  EYS_DURUM); güncel durum `sms.snapshot()` ile türetilir.
- **Kayıt merkezi** — personel girişleri, acil durum, görüşme, operasyon, asistan sorguları, denetim kaydı.
  Personel kendi görüşmelerini, yönetici herkesinkini görür.
- **Bildirimler** — kişiye ve rolüne gelen olay bildirimleri, "Gördüm, onaylıyorum"; yönetici için bildirim
  kuralları (olay türü × rol, ek adresler, üst kademe) ve e-posta sunucusu ayarı. Bildirimi üreten olaylar: acil
  durum, MINIMUM / MAYDAY FUEL, TCAS RA / ayrım kaybı, divert, kısıtlı saha ihlali, hesap kilitlenmesi, bütünlük
  bozulması, istasyon ayarı değişikliği, vardiya devri. Çağıran kod `notify.post(...)` kullanır (arka planda).
- **Vardiya devri** — otomatik durum özeti + not + devam eden işler; devralan aynı rolde ve PIN'iyle onaylar;
  hash zincirli kayıt ve PDF tutanak. Kendi rolünün geçmişi; yönetici tüm rolleri görür.
- **Güvenlik operasyon merkezi** — tehdit analizi, oturumlar, köprü güvenlik duvarı, erişim politikası,
  program bütünlüğü, yetki matrisi (siber güvenlik + yönetici). Siber güvenlik personel açamaz, operasyon
  verisini göremez.
- **Personel ve erişim** — hesap, rol, PIN yönetimi (yalnızca yönetici).
- **Operasyon asistanı** — rol yetkili karar destek komutları.

Oturum güvenliği: istasyon adıyla oturum kaydı, 15 sn heartbeat, uzaktan sonlandırma, ekran kilidi, azami oturum
süresi, geçici PIN'in ilk girişte değiştirilmesi, PIN ömrü, mesai dışı / yetkisiz istasyon tespiti.

**Yazdırma**: her PDF `app.deliver_pdf(yol, başlık)` ile verilir; `gokvatan/printing.py` ağ → USB sırasıyla
dener, olmazsa belge kaydedilir ve sağ altta bildirim (`ui/printing.py` ToastStack) gösterilir. Ayar:
`config/yazdirma.json` (otomatik, tercih edilen yazıcı, kopya).

## 6. Veri ve merkezi sunucu mimarisi

Tüm kalıcı veri `cockpit_ai/store.py` üzerinden geçer ve iki türdür:
- **Belgeler** (`accounts`, `sessions`, `policy`, `notify` = bildirim kuralları): sürüm numaralı; `get` → (veri, sürüm), `put(veri, sürüm)`
  sürüm uyuşmazsa `Conflict`; `update(fn)` çakışmada otomatik yeniden dener.
- **Kayıtlar** (`audit`, `comms`, `oplog`, `handover`, `notify`, `sms`, `notam`): yalnızca eklenir, her kayıt öncekinin hash'ine bağlıdır
  (`prev`, `hash` = SHA-256(prev + sıralı JSON)); `verify_rows` zinciri doğrular.

**Yerel mod** (varsayılan): `LocalStore`, veriler `~/GOKVATAN` (Windows: `Belgeler\GOKVATAN`) altında JSON / JSONL.
`GOKVATAN_HOME` ortam değişkeni veri klasörünü değiştirir (testler bunu kullanır).

**Sunucu modu (v5.0, API v2)**: `config/station.json` içinde `{"mode": "server", "url", "key", "ca"}` varsa
`RemoteStore` kullanılır. İki kimlik: `X-Station-Key` (istasyon) ve girişte alınan `Authorization: Bearer` jetonu
(personel; istasyona ve oturuma bağlı). Güvenlik kararlarının hepsi sunucudadır:
- `cockpit_ai/server/app.py` uçları: `/v2/auth/login|verify|logout`, `/v2/session/open|heartbeat|close`,
  `/v2/sessions[/{sid}/revoke]`, `/v2/accounts/...` (oluştur, PIN, rol, aktif, kilit, e-posta, sil), `/v2/doc/{ad}`,
  `/v2/log/{ad}` (+ `/verify`), `/v2/bootstrap` (yalnızca hiç hesap yokken), `/v2/status`, `/v2/health`.
- Sunucu mevcut alan kodunu (`AccountStore`, `SessionRegistry`, `SecurityPolicy`) **değiştirmeden** kullanır:
  `store.use_store(ServerStore)` ve `policy.station_context(ad)` bağlam değişkenleriyle istek süresince depo ve
  istasyon adı sunucununkine çevrilir.
- Yetki kuralları `cockpit_ai/server/rules.py`: kayıt okuma kapsamı (tümü / yalnızca kendi / hiç), yazma izni,
  istasyona özel aktörler (`system`, `bridge`), anonim kayıtlar (`sms`, `notify`), belge okuma / yazma.
- Sunucu her kayda `by` (doğrulanmış personel) ve `station` ekler; istemcinin gönderdiği `prev/hash/by/station`
  yok sayılır. Hesap belgesi istemciye PIN özeti olmadan gider.
- İstemci tarafında `accounts.py` ve `sessions.py` sunucu modunda (`store.api >= 2`) ilgili uçları çağırır.
- Çevrimdışı: belgeler önbellekten (sürüm `"cevrimdisi"`, yazma engellenir), kayıtlar `gonderilecek.jsonl`
  kuyruğuna (`X-Spool-User` / `X-Spool-Session` ile gönderilir; sunucu `offline`, gerekirse `unverified` işaretler).
  Çevrimdışı giriş için `cache/cevrimdisi_giris.json` doğrulayıcısı (politika `offline_login_hours`).
- 5.1 güvenlik katmanları (sunucu):
  - `server/limits.py`: `LoginGuard` — hatalı PIN (istasyon, ağ adresi) ve geçersiz istasyon anahtarı (ağ adresi)
    başına sınır; HTTP 429 + `Retry-After`, `LOGIN_RATE_LIMIT` kaydı. Ortam: `GOKVATAN_LIMIT_STATION|ADDRESS|KEY`.
  - Bildirim: istasyon yalnızca `BILDIRIM_ISTEK` / `BILDIRIM_ONAY` yazar; sunucu kurala göre işler, e-postayı
    gönderir, 60 sn'de bir üst kademeye iletir. `/v2/notify/smtp|test`.
  - Dört göz: politika `four_eyes`; `AccountStore.check_cosign`, `SecurityPolicy.check_change`; onaysız istek
    HTTP 428 `cosign` → istemcide `CosignRequired` → `admin_gui.CosignDialog`.
  - `server/backup.py`: zip (manifest + dosya özetleri + zincir başları), yalnızca boş veritabanına geri yükleme.
  - `server/clientcheck.py` + `cockpit_ai/client_guard.py`: girişte `client` = sürüm, program özeti, işaretler;
    `GOKVATAN_MIN_CLIENT` (426), `GOKVATAN_CLIENT_CHECK` report/enforce/off (403 `client`), `CLIENT_INTEGRITY`.
- 5.2 işletme: `server/status.py` (`collect`, `render`, `warnings`) → `GET /v2/admin/status` (`security.manage`,
  `?verify=true` tüm zincirler) ve `--status`; güvenlik merkezinde *Sunucu durumu* sekmesi (yalnızca sunucu
  modunda). `--env-file` / `GOKVATAN_ENV_FILE` (Windows hizmeti parolayı kayıt defterine değil dosyaya yazar),
  `--create-admin --pin-stdin`. **Bilgisayar geneli istasyon ayarı** `/etc/gokvatan/station.json` veya
  `%ProgramData%\GOKVATAN\station.json` (`GOKVATAN_STATION_FILE` ile değişir): varsa kullanıcı ayarına üstün
  gelir, uygulamadan değiştirilemez, bozuksa program açılmaz.
- Kurulum belgeleri: `docs/SUNUCU_KURULUM.md`, `docs/ISTASYON_KURULUM.md`, `docs/ISTEMCI_KORUMASI.md`.
- 5.3 belgeler: `docs/MIMARI.md` (bileşenler, şema, akışlar, güven sınırları G1–G7), `docs/TEHDIT_MODELI.md`
  (STRIDE, karşı önlem → test, kalan riskler), `docs/IZLENEBILIRLIK.md` (85 gereksinim; `tests/test_traceability.py`
  her testin bir gereksinime bağlı ve her başvurunun geçerli olduğunu denetler), `docs/TEST_KAPSAMI.md`.
- 5.4 gözetim verisi: `avionics/adsb.py` (`parse_sbs`, `parse_json`, `Tracker`, kayıt biçimi `format_record` /
  `read_records`), `gokvatan/traffic.py` (`SbsSource`, `JsonSource`, `ReplaySource`, `Recorder`, ayar
  `load_config` / `save_config`, bilgisayar geneli `trafik.json`), `gokvatan/ops.py` (`LiveFlight`,
  `OpsEngine.set_source` / `traffic()` / `state()` / `get()`; canlı kipte simülasyon ilerlemez, plan nesneleri
  değişmez), `gokvatan/ui/trafficsrc.py`, `gokvatan/surveillance_check.py`. Güven sınırı G8.
- 5.5 kurulum: `gokvatan/kurulum/motor.py` (`Manifest`, `build_manifest`, `Install.update / stage / activate /
  rollback / prune`, `staged_version`, başlatıcı metni), `kaynak.py` (`FolderSource`, `ServerSource`),
  `__main__.py` (komut satırı), `sihirbaz.py` (Tk sihirbaz; `build_command` betik komutunu üretir),
  `cockpit_ai/server/updates.py` (`UpdateFeed`). Betikler `[adım/toplam]` satırları yazar. Güven sınırı G9.
  Kurulu istasyonda: `gokvatan --kurulum durum | guncelle --sunucu | geri-al`.

## 7. Çalıştırma

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python main.py                                          # ilk açılışta Sistem Yöneticisi kurulumu
python -m pytest -q                                     # testler
pip install -r requirements-server.txt                  # yalnızca sunucu bilgisayarında
python gokvatan_server.py --add-station OPS-01          # sunucu: istasyon anahtarı
python gokvatan_server.py --create-admin 1001 --name "Ad Soyad"
python gokvatan_server.py --host 0.0.0.0 --port 8790 --cert sunucu.crt --key sunucu.key   # ayrıntı: docs/SUNUCU_KURULUM.md
python main.py --istasyon                               # istasyonu sunucuya bağla
python gokvatan_server.py --status                      # sunucu durumu
cp .env.example .env && docker compose up -d --build    # Docker ile sunucu + PostgreSQL
sudo ./deploy/linux/install-server.sh --cert s.crt --key s.key    # Linux hizmeti; Windows: deploy\windows\*.ps1
```

VS Code: klasörü açın, *Run and Debug* panelinden çalıştırma ayarını seçin.

## 8. Çalışma kuralları (yeni sohbette de geçerli)

- **Dil**: arayüz, mesajlar, kayıt açıklamaları, belgeler ve commit mesajları **Türkçe**. Kod tanımlayıcıları
  İngilizce olabilir.
- **Tasarım**: gerçek havalimanı personelinin kullanacağı ciddiyette, sade ve profesyonel. **Emoji yok**, süs
  yok, "yapay zekâ ile yapılmış" izlenimi veren kart / gradyan / maskot yok. Ortak tema (`theme.py`): koyu gri
  zemin, `T.Dialog`, `T.Tile`, `T.tree`, `T.section`, `T.page_header`, `T.form_grid`. Uyarı renkleri:
  OK yeşil, CAUTION amber, WARNING kırmızı.
- **Güvenlik**: her yeni işlem bir izinle korunur (`require`) ve denetim kaydına yazılır; hassas içerik (PIN,
  görüşme metni) denetim kaydına yazılmaz; en az yetki ilkesi.
- **Test**: her yeni modül için pytest testi; **her yeni test `docs/IZLENEBILIRLIK.md` içinde bir gereksinime
  bağlanır** (bağlanmazsa `test_traceability` düşer). Arayüz değişiklikleri `xvfb-run` altında ekran
  görüntüsüyle kontrol edilir; yeni pencere / modül `tests/test_gui.py` duman testlerine eklenir. Kapsam grup
  alt sınırlarının altına düşmemeli (`docs/TEST_KAPSAMI.md`). PBKDF2 gibi yavaş işlemler arayüzü dondurmamak
  için iş parçacığında yapılır.
- **Sürüm**: tek kaynak `gokvatan/__init__.py` ve `pyproject.toml` (aynı olmalı; testle denetlenir).
- **Git**: dal `claude/modest-hopper-ca0zy5`; pull request yalnızca istenirse. Oluşturulan zip dosyaları depoya
  eklenmez.
- **Otomatik test**: her gönderimden sonra GitHub Actions sonucu denetlenir (`gh api
  repos/YigitMertoglu/YigitMertoglu/actions/runs?per_page=1`, iş günlükleri `actions/jobs/<id>/logs`). Windows
  betikleri UTF-8 BOM + CRLF ile kaydedilir; metin dosyaları her platformda LF (`.gitattributes`).

## 9. Sonraki adım fikirleri

1. **Gerçek ortamda deneme**: kurumun Windows 10/11 istasyonlarında (GPO, vekil sunucu, virüs koruması) ve çok
   bilgisayarlı ağda kurulum; tehdit modelindeki kalan risklerin kurumla değerlendirilmesi (çevrimdışı giriş
   süresi, TLS zorunluluğu, hız sınırının tek süreçte tutulması).
2. **İmzalı dağıtım** (Python'u içinde taşıyan kurulum programı 5.5'te yapıldı): exe'nin kod imzalama
   sertifikasıyla imzalanması (SmartScreen uyarısı kalkar); dağıtılan dosya listesinin çevrimdışı anahtarla
   imzalanması; paket özetlerinin sabitlenmesi (`--require-hashes`); WDAC / AppLocker için yayıncı kuralı.
3. **AIS bağlantısı**: NOTAM gelen klasörünü besleyen otomatik aktarım (kurumun AIS / EAD erişimiyle).
4. **Gözetim verisi, ikinci adım** (ADS-B 5.4'te yapıldı): gerçek alıcı kaydıyla QC K-1 karşılaştırması;
   kurumun onaylı gözetim verisi ASTERIX CAT021 / CAT062 (resmi şartname ve örnek veri gerekir); MLAT ile çapraz
   doğrulama.
5. **Kapı ve apron planlama**: park pozisyonu atama, çakışma kontrolü, yer hizmetleri ile koordinasyon.
6. İstasyon bazlı yetki (ör. kule istasyonundan yalnızca kule rolü) ve kayıt arşivleme (zincir kanıtıyla).
7. SMS bildirimi (kurum bir SMS sağlayıcısıyla anlaşırsa `notify.py` içine ikinci kanal olarak eklenir).
