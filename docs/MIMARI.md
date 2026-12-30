# GÖKVATAN — Mimari belgesi

Sürüm 5.6 itibarıyla geçerlidir. Bu belge sistemin bileşenlerini, verinin nasıl aktığını, güven sınırlarını ve
kurulum biçimlerini anlatır. Tehditler ve karşı önlemler `docs/TEHDIT_MODELI.md`, gereksinimlerin koda ve
testlere izlenmesi `docs/IZLENEBILIRLIK.md` dosyasındadır.

Kapsam: sivil havacılık operasyon ve emniyet karar destek yazılımı. Sistem uçağı, hava trafik kontrol
sistemlerini veya başka bir operasyonel sistemi **yönetmez**; personele hesap, uyarı ve kayıt desteği verir.
Nihai karar yetkili personeldedir.

---

## 1. Genel görünüm

```
                    Kurum ağı (yalnızca etki alanı / özel ağ)                    İnternet (isteğe bağlı)
 ┌──────────────────────────────┐                                            ┌─────────────────────────┐
 │ İstasyon (Windows / Linux)   │      HTTPS, API v2                         │ aviationweather.gov     │
 │  main.py → gokvatan.ui       │  X-Station-Key + Bearer jeton              │  (METAR)                │
 │   ├─ gokvatan (operasyon)    │ ─────────────────────────────┐             │ api.open-meteo.com      │
 │   ├─ avionics (hesap)        │                              │             │  (yüksek irtifa rüzgarı)│
 │   └─ cockpit_ai (erişim,     │                              ▼             └───────────▲─────────────┘
 │       kayıt, depo)           │                 ┌──────────────────────────┐            │ yalnızca
 │  RemoteStore ── önbellek,    │                 │ Merkezi sunucu           │            │ istasyondan,
 │   çevrimdışı kuyruk          │                 │  gokvatan_server.py      │            │ yoksa çalışmaya
 │  Köprü 127.0.0.1:8765 (EFB)  │                 │  FastAPI + Uvicorn       │            │ devam edilir
 └──────────────────────────────┘                 │  cockpit_ai.server       │
            ... N istasyon ...                    │   ├─ app (uçlar, yetki)  │       ┌──────────────────┐
                                                  │   ├─ db (SQLAlchemy)     │ SMTP  │ Kurum e-posta    │
                                                  │   ├─ limits, clientcheck │──────▶│ sunucusu         │
                                                  │   ├─ backup, status      │       └──────────────────┘
                                                  │   └─ bildirim iletme     │
                                                  └────────────┬─────────────┘
                                                               │ SQL (psycopg 3)
                                                  ┌────────────▼─────────────┐
                                                  │ PostgreSQL 16 / SQLite   │
                                                  └──────────────────────────┘
```

İki çalışma kipi vardır:

| Kip | Veri nerede | Kimlik doğrulama | Kullanım |
|---|---|---|---|
| Yerel | İstasyondaki dosyalar (`~/GOKVATAN`, Windows: `Belgeler\GOKVATAN`) | İstasyonda (PBKDF2) | Tek bilgisayar, eğitim, sunucusuz deneme |
| Sunucu | Merkezi sunucunun veritabanı | **Sunucuda**; istemciye PIN özeti gitmez | Kurum içi çok istasyonlu çalışma |

Kip, istasyon ayarıyla belirlenir (bölüm 6). Uygulama kodu iki kipte aynıdır; fark yalnızca veri deposu
katmanındadır (`cockpit_ai/store.py`).

## 2. Bileşenler

### 2.1 İstemci (istasyon)

| Paket | Sorumluluk | Dış bağımlılık |
|---|---|---|
| `avionics/` | Havacılık hesap çekirdeği: STCA / TCAS-II (`conflict`), ICAO Annex 6 yakıt planı (`fuel`), A* rota (`routing`), kısıtlı sahalar (`airspace`), divert sıralaması (`diversion`), METAR (`weather`), EASA FTL (`fatigue`), motor trend (`health`), kuş çarpması (`birdstrike`), kinematik simülasyon (`sim`), ADS-B ayrıştırma ve iz birleştirme (`adsb`) | Yalnızca standart kütüphane; arayüzden bağımsız |
| `cockpit_ai/` | Erişim, güvenlik, kayıt ve veri katmanı: hesaplar ve PIN (`accounts`), izinler ve roller (`permissions`, 27 izin, 8 rol), oturumlar (`sessions`), erişim politikası (`policy`), hash zincirli kayıtlar (`audit`, `comms`), veri deposu (`store`), e-posta bildirimi (`notify`), istemci denetimi (`client_guard`), program bütünlüğü (`integrity`), tehdit bulguları (`threats`), localhost köprüsü (`bridge`, `firewall`), operasyon asistanı (`engine`) | `urllib` (sunucuyla konuşma); isteğe bağlı yerel Ollama |
| `gokvatan/` | Uygulama: uçuş verisi ve operasyon kaydı (`models`), simülasyon ve izleme motoru (`ops`), trafik kaynağı: alıcı bağlantısı, kayıt ve oynatma (`traffic`), uçuş tarifesi (`schedule`), kayıt doğrulama aracı (`surveillance_check`), vardiya devri (`handover`), Emniyet Yönetim Sistemi (`sms`), NOTAM (`notam`), otomatik yazdırma (`printing`), PDF raporlar (`reporting`), açılış (`intro`) | reportlab, pillow; isteğe bağlı pygame |
| `gokvatan/kurulum/` | Kurulum ve fark güncellemesi: sürüm dosya listesi, sürümlü yerleşim, sabit bağlantı, geri alma (`motor`), klasör / sunucu kaynağı (`kaynak`), komut satırı, kurulum sihirbazı (`sihirbaz`) | Yalnızca standart kütüphane; sihirbaz Tkinter |
| `gokvatan/ui/` | Tkinter / ttk arayüzü: ana pencere ve operasyon konsolu, harita (`scope`), güvenlik merkezi (`security`), kayıt merkezi, EYS, NOTAM, bildirimler, istasyon ayarı, trafik kaynağı (`trafficsrc`) | Tkinter |

Arayüz uzun süren işleri (PBKDF2, ağ çağrıları, yazıcı taraması, zincir doğrulama) iş parçacığında yapar;
sonuç ana döngüye `after` ile döner.

### 2.2 Merkezi sunucu

| Modül | Sorumluluk |
|---|---|
| `server/app.py` | FastAPI uygulaması: 31 uç (`/v2/...`), istek kimliği (`make_who`), yetki denetimi, hata eşlemesi, gövde sınırı (2 MB), bildirim iletme döngüsü |
| `server/db.py` | `ServerDB` (SQLAlchemy Core): belgeler, kayıtlar, zincir başları, istasyonlar, jetonlar; `ServerStore` (alan kodunun sunucu tarafında kullandığı depo) |
| `server/rules.py` | Yetki kuralları: kayıt okuma kapsamı (tümü / kendi / hiç), yazma izni, anonim kayıtlar, belge okuma / yazma, gizli hesap alanları |
| `server/limits.py` | Giriş hız sınırı: istasyon ve ağ adresi başına hatalı PIN, ağ adresi başına geçersiz istasyon anahtarı (bellekte) |
| `server/clientcheck.py` | İstemci denetimi politikası: en düşük sürüm (426), program özeti (`report` / `enforce` / `off`) |
| `server/backup.py` | Yedek (zip + manifest + dosya özetleri + zincir başları) ve boş veritabanına geri yükleme |
| `server/status.py` | Sunucu durumu: veritabanı, zincirler, istasyonlar, oturumlar, yedek yaşı, 24 saatlik güvenlik özeti, uyarılar |
| `server/cli.py` | Komut satırı: çalıştırma, `--add-station`, `--create-admin`, `--backup`, `--restore`, `--status`, `--import-v4`, `--env-file` |

Sunucu, istemcideki alan kodunu (`AccountStore`, `SessionRegistry`, `SecurityPolicy`, `notify`) **değiştirmeden**
kullanır. İstek süresince `store.use_store(ServerStore(db))` ve `policy.station_context(ad)` bağlam değişkenleri
deponun ve istasyon adının sunucununki olmasını sağlar. Böylece kurallar tek yerde yazılır ve iki kipte aynıdır.

## 3. Veri modeli

### 3.1 Belgeler ve kayıtlar

Tüm kalıcı veri iki türdür:

- **Belge** (`accounts`, `sessions`, `policy`, `notify`): tamamı tek seferde okunur ve yazılır; sürüm
  numaralıdır. `put(veri, sürüm)` sürüm uyuşmazsa `Conflict` verir; `update(fn)` çakışmada yeniden dener. İki
  istasyonun aynı anda yaptığı değişiklik birbirini ezmez.
- **Kayıt** (`audit`, `comms`, `oplog`, `handover`, `notify`, `sms`, `notam`): yalnızca eklenir. Her kayıt bir
  öncekinin özetine bağlıdır: `hash = SHA-256(prev + sıralı JSON)`. Silme veya değiştirme zincir
  doğrulamasında (`verify_rows`) ilk bozuk sıra numarasıyla ortaya çıkar.

### 3.2 Sunucu veritabanı şeması (sürüm 1)

| Tablo | Anahtar | İçerik |
|---|---|---|
| `gv_meta` | `key` | Şema sürümü, son yedek bilgisi |
| `gv_docs` | `name` | Belge (JSON), sürüm, son değiştiren |
| `gv_logs` | `log`, `seq` | Kayıt (JSON), zaman, olay, aktör, doğrulanmış personel (`by_user`), istasyon |
| `gv_log_heads` | `log` | Zincirin son sıra numarası ve özeti (ekleme sırasında kilitlenir) |
| `gv_stations` | `name` | İstasyon anahtarının SHA-256 özeti, oluşturma, son görülme |
| `gv_tokens` | `token_hash` | Personel jetonunun SHA-256 özeti, personel, istasyon, oturum, kapanış nedeni |

İstasyon anahtarı ve personel jetonu veritabanında **yalnızca özetle** tutulur; veritabanının sızması
anahtarları ve jetonları vermez. PIN'ler hesap belgesinde PBKDF2-HMAC-SHA256 (200 000 tur, hesap başına tuz)
özetiyle tutulur ve istemciye gönderilmez.

## 4. Ana akışlar

### 4.1 Oturum açma (sunucu kipi)

```
İstasyon                                   Sunucu
   │ POST /v2/auth/login                      │
   │  X-Station-Key, {staff_id, pin, client}  │
   │ ───────────────────────────────────────▶ │ 1. istasyon anahtarı → istasyon (yoksa 401 station;
   │                                          │    ağ adresi başına geçersiz anahtar sınırı → 429)
   │                                          │ 2. hız sınırı (istasyon / adres) → 429 + Retry-After
   │                                          │ 3. istemci denetimi: sürüm (426), özet (enforce: 403)
   │                                          │ 4. AccountStore.authenticate: PBKDF2, kilit, PIN ömrü,
   │                                          │    politika; hatalı PIN hız sınırı sayacına eklenir
   │                                          │ 5. jeton üret (32 bayt), özetini yaz; denetim kaydı
   │ ◀─────────────────────────────────────── │    {token, actor, station}
   │ POST /v2/session/open (Bearer)           │ 6. oturum kaydı (jetona bağlanır)
   │ POST /v2/session/heartbeat (periyodik)   │ 7. sonlandırılmış / süresi dolmuş → 401 session:*
```

Her sonraki istekte `make_who` istasyon anahtarını, jetonun **o istasyona** ait olduğunu, hesabın etkin
olduğunu ve oturumun sonlandırılmadığını denetler. İstemci 401 `session:*` aldığında oturumu kapatır ve giriş
ekranına döner. Başarılı girişten sonra istemci, çevrimdışı giriş için istasyona bağlı bir doğrulayıcıyı
kendi önbelleğine yazar (bölüm 4.3); sunucu PIN özetini hiçbir yanıtta göndermez.

### 4.2 Kayıt ekleme

İstemci `POST /v2/log/{ad}` ile kaydı gönderir. Sunucu istemcinin gönderdiği `prev`, `hash`, `by` ve `station`
alanlarını **yok sayar**; doğrulanmış personeli ve istasyonu kendisi yazar, zinciri kendisi hesaplar. Yazma izni
`rules.LOG_RULES` ile denetlenir. `sms` ve `notify` kayıtları anonim bildirime izin verir (bildirenin kimliği
yetkisiz okuyucuya gösterilmez).

### 4.3 Çevrimdışı çalışma

Sunucuya ulaşılamadığında `RemoteStore`:
- belgeleri son başarılı okumadan sunar (sürüm `"cevrimdisi"`; **yazma engellenir**: hesap, politika ve oturum
  değişikliği yapılamaz);
- kayıtları `gonderilecek.jsonl` kuyruğuna yazar, `gv-sync` iş parçacığı sunucu geri gelince gönderir. Sunucu bu
  kayıtları `offline: true` ile işaretler; gönderen oturum son 7 günde bulunamazsa `unverified` ekler;
- yeniden giriş yalnızca daha önce bu istasyonda sunucuya giriş yapmış personel için, politikadaki süre
  (`offline_login_hours`) boyunca, istasyona bağlı bir doğrulayıcıyla mümkündür.

### 4.4 Kritik işlemler (dört göz ilkesi)

Politika `four_eyes` açıkken rol değişikliği, hesap silme ve güvenlik politikası değişikliği ikinci yetkilinin
PIN onayını ister. Onaysız istek HTTP 428 `cosign` döner; istemci onay penceresini açar, ikinci yetkilinin
sicil ve PIN'i ile isteği yineler. Onaylayan, işlemi yapanla aynı kişi olamaz ve aynı izne sahip olmalıdır.

### 4.5 E-posta bildirimi

İstasyon yalnızca `BILDIRIM_ISTEK` ve `BILDIRIM_ONAY` kaydı yazar. Sunucu kurala göre alıcıları belirler,
e-postayı kurumun SMTP sunucusundan gönderir (SMTP parolası yalnızca sunucuda), tekrarı engeller ve 60 saniyede
bir onaylanmamış bildirimi üst kademeye iletir. Personel e-posta adresleri istemciye maskeli gider.

### 4.6 Gözetim verisi (ADS-B)

```
 ADS-B alıcısı (anten + dump1090 / readsb)          İstasyon
 ┌──────────────────────────────┐   TCP 30003, SBS-1     ┌───────────────────────────────────────────────┐
 │  1090 MHz → çözücü           │ ─────────────────────▶ │ traffic.SbsSource / JsonSource  (iş parçacığı)│
 │  /data/aircraft.json (HTTP)  │   veya HTTP, 1 sn      │   ├─ adsb.parse_sbs / parse_json  (doğrulama) │
 └──────────────────────────────┘   salt okunur          │   ├─ adsb.Tracker  (iz birleştirme, makullük) │
                                                         │   └─ Recorder → gozetim_kayitlari/*.log       │
 Kayıt dosyası ── traffic.ReplaySource (kaydın saati) ─▶ │ ops.OpsEngine._step_live  (500 ms)            │
                                                         │   ├─ plan eşleştirme (çağrı işareti)          │
                                                         │   ├─ STCA, saha, NOTAM, acil kod, kesinti     │
                                                         │   └─ LiveFlight → harita, liste, bildirimler  │
                                                         └───────────────────────────────────────────────┘
```

- Kaynak üç biçimde olabilir: SBS-1 (BaseStation) TCP akışı, aircraft.json (HTTP, saniyede bir) veya kayıttan
  oynatma. Simülasyon varsayılan kaynaktır; kaynak, `admin.users` veya `security.manage` iznine sahip personelce
  **Dosya → Trafik kaynağı** penceresinden değiştirilir ve değişiklik hemen uygulanır.
- Alıcıya yalnızca okumak için bağlanılır; alıcıya veri gönderilmez. Her satır uzunluk, biçim ve değer
  aralığı denetiminden geçer (bkz. `docs/TEHDIT_MODELI.md` G8).
- İz birleştirme: ICAO 24 bit adresi başına tek iz. Bir önceki konumdan 1.200 kt'tan hızlı gidilmesini gerektiren
  konum reddedilir (art arda üç tutarlı konum gelirse yeni yer kabul edilir: önceki konum hatalıymış). 12 sn
  konum gelmeyen iz **son konum** olarak gösterilir ve çatışma taramasından çıkar; 60 sn sonra düşer.
- Plan eşleştirme: izin çağrı işareti (ör. `THY1846`) bir uçuş planının çağrı işareti veya kimliğiyle (harf ve
  rakamlar, Türkçe harfler ASCII'ye çevrilerek) eşleşirse iz planın kimliğini, tipini ve rotasını alır. Plan kaydı
  değişmez. Eşleşmeyen iz ICAO adresi veya çağrı işaretiyle, veri bloğunda SSR koduyla gösterilir. Eşleşme için
  planın "Çağrı işareti" alanı hava aracının yayınladığı ICAO çağrı işaretiyle aynı yazılmalıdır.
- Uyarılar: STCA (yer sistemi çatışma öngörüsü; meydan çevresinde 6 NM ve meydan rakımı + 2.500 ft altında
  tarama yapılmaz), saha ihlali, NOTAM, acil durum kodu (7500 / 7600 / 7700 ve ADS-B acil durum alanı) ve
  **GÖZETİM VERİSİ YOK** (10 sn veri gelmezse; en üst öncelik). Gözetim verisinde yakıt bilinmediğinden yakıt
  uyarısı yoktur; hava aracındaki TCAS'ın tavsiyesi bilinmediğinden TCAS RA gösterilmez.
- Kayıt: "Gelen veriyi kaydet" açıkken ham satırlar zaman damgasıyla `gozetim_kayitlari/gozetim-*.log`
  dosyasına yazılır (256 MB'da yeni dosya). Kayıt, `python -m gokvatan.surveillance_check` ile rapora
  dönüştürülür (QC K-1).

### 4.7 Kurulum ve güncelleme

Kurulum motoru `gokvatan/kurulum/` altındadır (yalnızca standart kütüphane):

- `motor.py`: sürüm dosya listesi (`manifest.json`: yol, SHA-256, boyut; program özeti istemci denetimiyle aynı
  kural), sürümlü yerleşim (`surumler/<sürüm>`, `guncel.json`, `baslat.pyw`), hazırlama, doğrulama,
  etkinleştirme, geri alma, temizlik, kilit ve günlük.
- `kaynak.py`: dosyaların kaynağı: kurulum klasörü (`FolderSource`) veya merkezi sunucu (`ServerSource`,
  `/v2/update/manifest` ve `/v2/update/file/<özet>?gz=1`, istasyon anahtarıyla).
- `__main__.py`: komut satırı (`kur`, `guncelle`, `geri-al`, `durum`, `temizle`, `manifest`).
- `sihirbaz.py`: Tkinter kurulum sihirbazı; seçimlere göre `deploy/` altındaki betiği çalıştırır.
- Sunucu tarafı: `cockpit_ai/server/updates.py` sunucunun kendi istasyon dosyalarından listeyi üretir.
- Windows kurulum programı (`GOKVATAN-Kurulum-<sürüm>.exe`, `deploy/windows/gokvatan.iss`): Inno Setup taşıyıcısı;
  Python çalışma ortamını (`<kurulum>\python`) ve paketleri koyar, `install-client.ps1`'i `-Python` ve `-Wheels`
  ile çalıştırır, sonucu denetler. İçeriği `deploy/windows/exe_hazirla.py` hazırlar, `build-exe.ps1` derler.

```
 kaynak (klasör / sunucu)          istasyon kurulum kökü
 manifest.json ───────────────►  1. listeyi doğrula (yol, özet, boyut, program özeti)
                                  2. surumler/.<yeni>.yarim/ hazırla:
 değişen dosyalar ────────────►      özeti aynı yerel dosya → sabit bağlantı (yeniden özetlenir)
                                     değişen / bozuk dosya  → kaynaktan al, özetle karşılaştır
                                  3. tüm klasörü listeye karşı doğrula, bağımlılık (gerekirse), derle
                                  4. surumler/<yeni>/ adını ver, guncel.json'u atomik değiştir
                                  5. etkin + önceki dışındaki sürümleri sil, günlüğe yaz
```

Açık program etkilenmez; başlatıcı bir sonraki açılışta `guncel.json`'daki sürümü çalıştırır. Çalışan program
dakikada bir daha yeni bir sürümün etkinleştirilip etkinleştirilmediğine bakar ve durum çubuğunda bildirir.

## 5. Güven sınırları

| No | Sınır | Karşı taraf neye güvenmez | Ana önlemler |
|---|---|---|---|
| G1 | Personel ↔ istasyon programı | Personelin programı değiştirmediğine | Salt okunur kurulum, `-E -s`, bilgisayar geneli istasyon ayarı, program özeti, işletim sistemi uygulama denetimi (AppLocker / WDAC / SELinux) |
| G2 | İstasyon ↔ ağ ↔ sunucu | Ağın gizli ve bütün olduğuna; istemcinin dürüst olduğuna | TLS (kurum kök sertifikası), istasyon anahtarı, istasyona bağlı jeton, tüm kararlar sunucuda, hız sınırı, gövde sınırı |
| G3 | Sunucu süreci ↔ işletim sistemi | Sürecin ele geçirilmeyeceğine | Yetkisiz hesap (`gokvatan` / LOCAL SERVICE / uid 10001), sıkılaştırılmış systemd birimi, salt okunur kök (Docker), gizli dosyalar yalnızca hizmet hesabına okunur |
| G4 | Sunucu ↔ veritabanı | Veritabanı yöneticisinin kayıtları değiştirmeyeceğine | Hash zincirleri ve zincir başları (değişiklik ortaya çıkar), anahtar / jeton yalnızca özetle, yedekte dosya özetleri |
| G5 | Sunucu ↔ SMTP | — | Parola yalnızca sunucuda; STARTTLS / SSL |
| G6 | İstasyon ↔ dış veri (METAR, rüzgar) | Verinin doğru olduğuna | Yalnızca karar desteği; yoksa program çalışır; operasyonel karar onaylı kaynaklardan |
| G8 | İstasyon ↔ ADS-B alıcısı | Verinin doğru ve dürüst olduğuna (ADS-B kimlik doğrulamasızdır) | Salt okunur bağlantı, satır / tampon / yanıt boyutu sınırı, alan doğrulama, imkânsız sıçrama reddi, iz sayısı sınırı, kesinti uyarısı; yalnızca karar desteği |
| G9 | Güncelleme kanalı (kurulum kaynağı / sunucu → istasyon) | Dağıtılan dosyaların değiştirilmediğine | TLS ve istasyon anahtarı; her dosyanın SHA-256 özeti ve boyutu denetlenir; yol denetimi; ayrı klasörde hazırlama, tam doğrulama, atomik etkinleştirme; eski sürüme düşürme reddi; iki sürüm saklama |
| G10 | İstasyon ↔ uçuş tarifesi kaynağı (dosya / servis) | Verinin doğru ve eksiksiz olduğuna | Salt okuma, boyut ve satır sınırı, alan doğrulama, son geçerli tarifeyi koruma ve kesinti uyarısı; anahtar yalnızca https ile ve yalnızca tanımlı sunucuya |
| G7 | Köprü (127.0.0.1) ↔ yerel araçlar (EFB) | Yerel sürecin yetkili olduğuna | Yalnızca geri döngü adresi, `X-Bridge-Token` (sabit zamanlı karşılaştırma), IP izin listesi, istek sınırı, acil kilit, 64 KB gövde, denetim kaydı |

Ayrıntılı tehditler: `docs/TEHDIT_MODELI.md`.

## 6. Yapılandırma

| Ayar | Yer | Kim değiştirir |
|---|---|---|
| İstasyon ayarı (kip, sunucu adresi, anahtar, kök sertifika) | Bilgisayar geneli: `/etc/gokvatan/station.json`, `%ProgramData%\GOKVATAN\station.json` (`GOKVATAN_STATION_FILE`); yoksa kullanıcı klasöründe `config/station.json` | Bilgisayar geneli: yalnızca yönetici (kurulum betiği). Varsa kullanıcı ayarına üstün gelir; bozuksa program açılmaz |
| Erişim politikası (deneme sınırı, kilit, oturum süresi, dört göz, istasyon izin listesi, çevrimdışı giriş) | `policy` belgesi | `security.manage` izni (+ dört göz) |
| Sunucu ortamı (`GOKVATAN_DB_URL`, TLS, istemci denetimi, hız sınırı) | Ortam değişkenleri veya `--env-file` (`/etc/gokvatan/sunucu.env`, `C:\ProgramData\GOKVATAN-Sunucu\sunucu.env`, Docker `.env`) | Sunucu yöneticisi; dosya yalnızca yönetici ve hizmet hesabına okunur |
| SMTP | Sunucu veritabanı (`/v2/notify/smtp`) | `notify.manage` izni |
| Uçuş tarifesi kaynağı (kapalı, dosya, servis adresi ve anahtarı, meydan, sütun eşlemesi) | Bilgisayar geneli `tarife.json` (istasyon ayarıyla aynı klasör); yoksa kullanıcı klasöründe `config/tarife.json` | Trafik kaynağıyla aynı. Anahtar denetim kaydına ve tarife önbelleğine yazılmaz |
| Trafik kaynağı (simülasyon, SBS adresi, aircraft.json adresi, kayıt dosyası, kayıt açık / kapalı) | Bilgisayar geneli: `/etc/gokvatan/trafik.json`, `%ProgramData%\GOKVATAN\trafik.json` (istasyon ayarıyla aynı klasör); yoksa kullanıcı klasöründe `config/trafik.json` | Bilgisayar geneli: yalnızca yönetici. Varsa uygulamadan değiştirilemez. Aksi halde `admin.users` veya `security.manage`; her değişiklik denetim kaydına yazılır |

## 7. Kurulum görünümleri

### 7.1 Tek istasyon (yerel kip)

`python main.py`. Veri kullanıcı klasöründe. İlk açılışta Sistem Yöneticisi oluşturulur. Eğitim ve deneme için.

### 7.2 Merkezi sunucu, işletim sistemi hizmeti

```
Linux sunucu                                   Windows sunucu
  /opt/gokvatan-sunucu   program (root, 755)     C:\Program Files\GOKVATAN-Sunucu   program, nssm.exe
  /etc/gokvatan/sunucu.env, tls/  (640)          C:\ProgramData\GOKVATAN-Sunucu      sunucu.env, tls, logs, yedek
  /var/lib/gokvatan      veri (gokvatan)         Hizmet: GOKVATAN-Sunucu (NSSM, LOCAL SERVICE, otomatik)
  gokvatan-server.service (sıkılaştırılmış)      Güvenlik duvarı: etki alanı + özel ağ
  gokvatan-sunucu  yönetim komutu                gokvatan-sunucu.cmd  yönetim komutu

İstasyon: /opt/gokvatan (Linux), C:\Program Files\GOKVATAN (Windows); personel yalnızca okur ve çalıştırır.
```

Kurulum: `deploy/linux/*.sh`, `deploy/windows/*.ps1`; belgeler `docs/SUNUCU_KURULUM.md`,
`docs/ISTASYON_KURULUM.md`.

### 7.3 Docker

`docker compose`: `db` (postgres:16-alpine, adlandırılmış birim) ve `server` (python:3.12-slim tabanlı imaj,
uid 10001, salt okunur kök, `cap_drop: ALL`, `no-new-privileges`, sağlık denetimi). TLS dosyaları `./tls`
klasöründen salt okunur bağlanır.

### 7.4 Ölçek

Sunucu tek süreçtir. Hız sınırı sayaçları süreç belleğindedir; birden fazla süreç / sunucu çalıştırılırsa
sayaçlar paylaşılmaz (sınır süreç başına uygulanır). Kurumun tek havalimanı ölçeğinde (onlarca istasyon) tek
süreç yeterlidir; yatay ölçek gerekirse hız sınırı ortak bir depoya taşınmalıdır (bkz. tehdit modeli, kalan
riskler).

## 8. Dış bağımlılıklar

| Bağımlılık | Nerede | Amaç | Yoksa |
|---|---|---|---|
| Python 3.11+ | Her yerde | Çalışma ortamı | — |
| Tkinter | İstasyon | Arayüz | Program açılmaz |
| reportlab, pillow | İstasyon | PDF, görüntü | PDF / görüntü işlevleri çalışmaz |
| pygame | İstasyon (isteğe bağlı) | Uyarı sesi | Windows'ta winsound, aksi halde sessiz |
| FastAPI, Uvicorn, SQLAlchemy 2, psycopg 3 | Yalnızca sunucu | Sunucu | Sunucu çalışmaz; istemcide gerekmez |
| PostgreSQL 16 (veya SQLite) | Sunucu | Veritabanı | — |
| NSSM 2.24 | Windows sunucu | Hizmet sarmalayıcı | Kurulum betiği durur |
| Kurum SMTP sunucusu | Sunucu | E-posta bildirimi | Bildirim kaydı tutulur, e-posta gitmez |
| aviationweather.gov, api.open-meteo.com | İstasyon (isteğe bağlı) | METAR, yüksek irtifa rüzgarı | Elle METAR girişi; rüzgarsız hesap |
| Ollama (yerel, isteğe bağlı) | İstasyon | Operasyon asistanında serbest metin | Deterministik yanıtlar |
| Natural Earth | Programın içinde | Çevrimdışı harita | — |
| Tarife dosyası veya servisi (AODB) | Kurum ağında (isteğe bağlı) | Gerçek uçuş tarifesi | Son bilinen tarife (uyarıyla); hiç yoksa yerleşik örnek uçuşlar |
| ADS-B alıcısı (dump1090, readsb veya SBS-1 çıkışı veren başka çözücü) | Kurum ağında (isteğe bağlı) | Gerçek trafik | Simülasyon veya kayıttan oynatma |

## 9. Doğrulama

- `pytest` (258 test fonksiyonu, parametreli durumlarla birlikte 294 test; sunucu testleri SQLite ve PostgreSQL ile).
- GitHub Actions (`.github/workflows/test.yml`), her gönderimde: Linux Python 3.11 / 3.12 / 3.13 + PostgreSQL,
  pyflakes; Windows testler ve kurulum betikleri (istasyon, NSSM hizmeti, oturum, durdurma, kaldırma, dosya
  izinleri); Linux systemd kurulumu (`systemd-analyze security`); program özetinin Windows ve Linux'ta aynı
  olması; docker compose ile uçtan uca oturum; Python 3.12 işinde sanal ekranda arayüz duman testleri ve kapsam
  ölçümü.
- Test kapsamı: `docs/TEST_KAPSAMI.md`.
