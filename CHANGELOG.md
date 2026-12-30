# GÖKVATAN — Güncelleme listesi

Başlangıç noktası, ekibin yüklediği **v3.3** sürümüdür (tek dosyalık `main.py`, görsel radar, OSRM kara yolu
rotası, eksik `cockpit_ai` paketi). Aşağıda o sürümden bugüne yapılan tüm değişiklikler yeniden eskiye sıralıdır.

| Sürüm | Tarih | Özet |
|---|---|---|
| 5.6 | 31.12.2026 | Uçuş tarifesi: dosyadan veya servisten otomatik alma, geliş / gidiş ekranı, rötar ve iptal izleme |
| 5.5.1 | 29.12.2026 | GÖKVATAN logosu: giriş, üst çubuk, kilit ekranı, kurulum, simge ve PDF belgeler |
| 5.5 | 28.12.2026 | Windows kurulum programı (exe, Python içinde), kurulum sihirbazı (İleri / Geri / Son), fark güncellemesi (yalnızca değişen dosyalar, sabit bağlantı), sunucudan otomatik güncelleme |
| 5.4 | 28.12.2026 | Gerçek trafik: ADS-B alıcısı (SBS-1, aircraft.json), kayıt ve oynatma, STCA ve acil kod uyarıları, doğrulama aracı |
| 5.3.1 | 28.12.2026 | QC düzeltmeleri: bağlantı dönüşünde sayfa yenileme, küçük ekranda konsol düğmeleri, çakışmasız harita etiketleri |
| 5.3 | 28.12.2026 | Sertifikasyona hazırlık: mimari, tehdit modeli, izlenebilirlik, test kapsamı; iki güvenlik düzeltmesi |
| 5.2 | 28.12.2026 | Kurulum ve işletme: Docker, hizmet ve istasyon kurulum betikleri, sunucu durumu, otomatik test |
| 5.1 | 27.12.2026 | Güvenlik: giriş hız sınırı, e-posta bildirimi sunucuda, dört göz ilkesi, yedekleme, istemci denetimi |
| 5.0 | 27.12.2026 | Merkezi sunucu yeniden yazıldı: sunucu tarafı kimlik doğrulama, oturum, yetki, kayıt sahipliği; PostgreSQL |
| 4.6.1 | 27.12.2026 | Açılış animasyonu (Quinta Software), logo |
| 4.6 | 27.12.2026 | NOTAM içe aktarma, otomatik yazdırma (ağ → USB → kaydet), arayüz iyileştirmeleri |
| 4.5 | 27.12.2026 | Emniyet Yönetim Sistemi: olay bildirimi, risk matrisi, düzeltici faaliyet, göstergeler |
| 4.4 | 19.12.2026 | E-posta ile olay bildirimi, onay takibi ve üst kademeye iletme |
| 4.3 | 19.12.2026 | Merkezi sunucu (çok istasyonlu çalışma), vardiya devir teslimi |
| 4.2 | 18.12.2026 | Rol tabanlı modüller, kayıt merkezi, güvenlik operasyon merkezi, oturum güvenliği |
| 4.1 | 18.12.2026 | Arayüz baştan tasarlandı: ATC tarzı operasyon konsolu, çevrimdışı harita |
| 4.0 | 18.12.2026 | Havacılık hesap çekirdeği (`avionics`), güvenli erişim katmanı (`cockpit_ai`), VS Code projesi |
| 3.3 | — | Orijinal sürüm |

---

## 5.6 — Uçuş tarifesi bağlantısı (31.12.2026)

Yerleşik örnek uçuşların yerine havalimanının kendi tarifesi gelir. Kaynak tanımlanmadıkça program eskisi gibi çalışır.

- **Tarife kaynağı** (*Dosya → Tarife kaynağı*): CSV / JSON dosyası (ağ paylaşımı olabilir) veya HTTP(S) servisi. Türkçe
  ve İngilizce sütun adları tanınır, tanınmayanlar elle eşlenir; kaynak kaydedilmeden önce sınanır, atlanan satırlar
  nedenleriyle gösterilir. Denemek için uydurma uçuşlardan örnek dosya üretilebilir.
- **Uçuş tarifesi** ekranı: geliş / gidiş, planlanan ve güncel saat, kapı, park, bant, rötar, durum; süzme, arama, son
  değişiklikler, CSV; seçili uçuşu haritada gösterme ve yolcu hakları hesabına aktarma. Yeni izin: `schedule.view`.
- Rötar, iptal ve divertler genel bakışa, vardiya devrine, NOTAM denetimine ve bildirimlere yansır.
- Kaynak kesilirse son tarife korunur, **TARİFE GÜNCEL DEĞİL** uyarısı verilir.
- Gözetim verisi yokken havadaki uçuşlar haritada **tahmini konum** olarak işaretlenir; çatışma, yakıt ve saha
  uyarılarına katılmaz. ADS-B alıcısı bağlıysa tarife uçuşu izle eşleşir.
- Düzeltme: operasyon asistanı, çağrı işareti olmayan gözetim izini her soruyla eşleştirebiliyordu.

## 5.5.1 — GÖKVATAN logosu (29.12.2026)

- GÖKVATAN'ın kendi logosu ve uygulama simgesi eklendi (kaynak çizimler: `docs/marka/`). Kullanıldığı yerler: giriş
  penceresi, üst çubuk, kilit ekranı, *GÖKVATAN hakkında*, kurulum programı ve sihirbazı,
  pencere / görev çubuğu / kısayol simgesi, bütün PDF belgelerin sayfa başlığı ve yazıcı deneme sayfası.
- Kurum adı tanımlıysa PDF başlığında logonun yanında gösterilmeye devam eder.
- Quinta Software açılış animasyonu ve geliştirici logosu (giriş penceresinin altı, *Hakkında*) yerinde kaldı.
- Kısayol simgesi kurulum programı veya kurulum betiği çalıştırılınca yenilenir; yalnızca sunucudan otomatik
  güncellenen istasyonlarda program içi görseller değişir, kısayol simgesi eski kalır.

## 5.5 — Kurulum sihirbazı ve fark güncellemesi (28.12.2026)

Kurulum artık bilinen "İleri > İleri > Son" penceresiyle yapılır; güncellemeler her seferinde programın tamamını
indirip kopyalamaz, diskte birikmez. Veritabanı şeması değişmedi. Bu sürüme ilk geçiş, yeni sürümün kurulum
dosyalarıyla (sihirbaz veya betik) yapılır; 5.4 kurulumu (`app` klasörü) kendiliğinden yeni yerleşime taşınır ve
eski klasör silinir. Sonraki sürümler sunucudan otomatik gelebilir.

### Yeni
- **Windows kurulum programı** `GOKVATAN-Kurulum-5.5.0.exe`: indirilip çift tıklanan tek dosya; Türkçe kurulum
  penceresi (Hoş geldiniz → Klasör → Bağlantı: bağımsız / merkezi sunucu → Seçenekler → Kurulmaya hazır →
  Kuruluyor → *GÖKVATAN'ı şimdi başlat*). Python 3.12, Tkinter ve kütüphaneler içindedir; kurulum internetsiz
  yapılır, bilgisayarda Python gerekmez. Yeni sürümün exe'si güncelleme yapar: klasör sorulmaz, sunucu
  bağlantısı ve seçenekler korunur, Python'a dokunulmaz, programdan yalnızca değişen dosyalar yazılır. Eski
  sürümün exe'si onaysız geri dönmez. Sessiz kurulum parametreleri (`/SUNUCU`, `/ANAHTARDOSYASI`,
  `/KOKSERTIFIKA`, `/OTOMATIKGUNCELLEME`, `/MASAUSTU`) ve çıkış kodları. Kaldırma Python dahil her şeyi siler.
  Üretim: `deploy/windows/build-exe.ps1` (Inno Setup 6.7.3, sabit sürüm ve özet); her gönderimde gerçek Windows'ta
  derlenip kurulur, güncellenir ve kaldırılır.
- **Kurulum sihirbazı** (`KURULUM.cmd` çift tıklama / `./kurulum.sh`): Hoş geldiniz (kurulacak ve kurulu sürüm)
  → Kurulum türü (istasyon / merkezi sunucu) → Klasör (gerekli ve boş alan, "5.4.0 -> 5.5.0 güncelleme") →
  Bağlantı (bağımsız / sunucu: adres, istasyon anahtarı, kök sertifika, *Bağlantıyı sına*) → Seçenekler
  (masaüstü kısayolu, otomatik güncelleme) → Özet → Kurulum (ilerleme çubuğu, *Ayrıntıları göster*) →
  Tamamlandı (*GÖKVATAN'ı şimdi başlat*). Sunucu türünde *Sunucu ayarları* (SQLite / PostgreSQL, TLS
  sertifikası, Windows'ta NSSM, hizmeti başlat). Her adım girdiyi doğrular; hata sayfası nedeni ve günlüğün son
  satırlarını gösterir, *Geri* ile yeniden denenir. İstasyon anahtarı ve veritabanı parolası günlükte gizlenir.
  Program, yönetici olmayan kullanıcı hesabıyla açılır. Sihirbaz yalnızca arayüzdür; kurulum betikleri aynen
  komut satırından ve toplu dağıtım araçlarıyla kullanılabilir.
- **Python yoksa** (Windows): kurulum klasöründeki python.org kurulum dosyası (`python-3.12.x-amd64.exe`) imzası
  doğrulanarak tüm kullanıcılar için, Tcl/Tk ile, sessizce kurulur; internetten bir şey indirilmez.
- **Sürümlü yerleşim**: `surumler/<sürüm>/` (her sürümün kendi klasörü ve `manifest.json` dosya listesi),
  `guncel.json` (etkin ve önceki sürüm), `baslat.pyw` (etkin sürümü çalıştıran başlatıcı), ortak `venv`.
- **Fark güncellemesi** (`gokvatan/kurulum/motor.py`): yalnızca SHA-256 özeti değişen dosyalar alınır;
  değişmeyenler önceki sürüme **sabit bağlantıyla** (hard link, NTFS ve Linux) bağlanır, diskte ikinci kez yer
  tutmaz. Etkin ve bir önceki sürüm saklanır, daha eskileri silinir. Bağımlılıklar yalnızca `requirements.txt`
  değiştiğinde ve önbelleksiz kurulur. Ölçüm: tek dosyası değişen sürümde 78 dosyadan 2'si alındı (10,9 KB);
  iki sürüm diskte 7,9 MB yerine 4,0 MB.
- **Güvenli güncelleme**: yeni sürüm ayrı klasöre hazırlanır, tamamı dosya listesine karşı doğrulanmadan
  etkinleşmez, etkin sürüm tek atomik yazmayla değişir; hata olursa yarım klasör silinir ve eski sürüm çalışmaya
  devam eder. Kurcalanmış yerel dosya yeni sürüme taşınmaz, kaynaktan temizi alınır ("onarıldı"). Eski sürüme
  düşürme reddedilir. Kilit, boş alan denetimi, günlük (`guncelleme.jsonl`, 256 KB'ta kısaltılır).
- **Sunucudan otomatik güncelleme**: merkezi sunucu kendi istasyon dosyalarını dağıtır
  (`/v2/update/manifest`, `/v2/update/file/<özet>?gz=1`; istasyon anahtarı gerekir, sunucu kodu dağıtılmaz,
  `GOKVATAN_UPDATE=off` ile kapatılır). Kurulumda `-AutoUpdate` / `--auto-update` ile istasyon açılıştan 3 dk
  sonra ve her gün 03:30'da sunucudaki sürümü denetler, yalnızca değişen dosyaları sıkıştırılmış olarak indirir
  (Windows: SYSTEM hesabıyla "GOKVATAN Güncelleme" görevi; Linux: `gokvatan-guncelleme.timer`, sıkılaştırılmış).
  Sunucu yükseltilince istasyonlar da yükselir; sunucunun program özeti onaylı olduğu için `enforce` kipinde de
  oturum açılır.
- **Açık programda bildirim**: arka planda yeni sürüm etkinleştirilirse durum çubuğunda "Yeni sürüm X kuruldu;
  program yeniden açıldığında başlar" görünür ve operasyon kaydına "Program güncellemesi" yazılır.
- **Komut satırı**: `python -m gokvatan.kurulum kur | guncelle | geri-al | durum | temizle | manifest`; kurulu
  istasyonda `gokvatan --kurulum durum`, `sudo gokvatan --kurulum geri-al`.
- **Windows**: Ayarlar → Uygulamalar listesinde "GÖKVATAN" (sürüm, yayıncı, boyut) ve *Kaldır* (yönetici onayı
  ister; görev, kısayollar ve kayıt silinir; istasyon ayarı ve personel verileri korunur). `-NoDesktopShortcut`.

### Değişen
- `install-client.ps1` / `install-client.sh` sürümlü yerleşimi kurar ve `[adım/toplam]` ilerleme satırları yazar;
  yeniden çalıştırıldığında program güncelse hiçbir dosya kopyalanmaz.
- Kısayollar ve `gokvatan` komutu `baslat.pyw`'yi açar; menü simgesi kurulum köküne kopyalanır.
- Docker imajına `requirements.txt` eklendi (istasyon dosya listesinde gerekli).
- Tehdit modeline G9 (güncelleme kanalı), izlenebilirlik tablosuna KUR-08 … KUR-15 eklendi.

### Güncelleme notu
- 5.4'ten: yeni sürümün kurulum dosyalarıyla sihirbaz veya betik çalıştırılır. Eski `app` klasöründeki dosyalar
  yeni yerleşimde yeniden kullanılır (yalnızca değişenler kopyalanır), sonra `app` silinir. 5.4 programı açıksa
  `app` silinemeyebilir; bir sonraki güncellemede yeniden denenir.
- Otomatik güncelleme isteniyorsa istasyon kurulumu `-AutoUpdate` / `--auto-update` ile (veya sihirbazda) bir
  kez yeniden çalıştırılır; sunucunun da 5.5 olması gerekir (eski sunucuda dağıtım ucu yoktur).
- Siber güvenlik sorumlusu güncellemeden sonra bütünlük taban çizgisini yeniden alır.

### Bilinen sınırlar
- `GOKVATAN-Kurulum-<sürüm>.exe`, `KURULUM.cmd` ve betikler imzasızdır; Windows SmartScreen ilk açılışta
  "Windows bilgisayarınızı korudu" uyarısı verir (*Ek bilgi* → *Yine de çalıştır*). Kurumda kod imzalama
  sertifikasıyla imzalanmalıdır; o zamana kadar exe'nin SHA-256 özeti sürüm notundaki değerle karşılaştırılır.
- Dağıtılan dosya listesi ayrıca imzalanmaz; güven çapası TLS ile bağlanılan merkezi sunucudur (TEHDIT_MODELI
  G9-1). Listenin çevrimdışı anahtarla imzalanması yol haritasındadır.
- Sihirbaz Linux'ta sanal ekranda test edildi; Windows'ta sihirbaz penceresi elle denenmedi (betikler ve
  zamanlanmış görev Windows'ta otomatik testte gerçek makinede denenir). Exe'nin sessiz kurulumu, güncellemesi
  ve kaldırılması gerçek Windows'ta otomatik testte, pencereleri Wine'da denendi; pencereler gerçek Windows'ta
  elle tıklanmadı.

## 5.4 — Gerçek trafik verisi (28.12.2026)

Harita artık dahili simülasyonun yanında gerçek bir ADS-B alıcısından gelen trafiği gösterebilir. QC koşulu K-1
("gerçek gözetim verisiyle doğrulama") için gereken araçlar bu sürümle hazırdır; koşulun kapanması gerçek bir
alıcıdan alınmış kayıtla yapılacak karşılaştırmaya bağlıdır. Veritabanı şeması ve sunucu değişmedi; istemci
güncellenir (istemci denetimi `enforce` kipindeyse yeni özet sunucuda onaylanır).

### Yeni
- **Trafik kaynağı** (*Dosya → Trafik kaynağı*, yönetici veya siber güvenlik sorumlusu): simülasyon,
  ADS-B alıcısı (SBS-1 / BaseStation, TCP 30003), ADS-B alıcısı (aircraft.json, HTTP) veya kayıttan oynatma.
  Değişiklik hemen uygulanır, denetim kaydına ve bildirime yazılır. Bilgisayar geneli `trafik.json` varsa
  uygulamadan değiştirilemez. *Kaynağı sına* düğmesi kaydetmeden önce 4 saniye dinler ve sonucu söyler.
- **Alıcı bağlantısı** (`gokvatan/traffic.py`): salt okunur; bağlantı koparsa 2–30 sn aralıkla yeniden
  denenir. **Gelen veriyi kaydet** açıkken ham satırlar zaman damgasıyla `gozetim_kayitlari/` altına yazılır.
- **Ayrıştırma ve iz birleştirme** (`avionics/adsb.py`, yalnızca standart kütüphane): SBS mesaj türleri 1–8 ve
  aircraft.json (readsb ve eski dump1090 alanları); değer aralığı denetimi; ICAO adresi başına tek iz; fiziksel
  olarak imkânsız konum sıçraması reddi; hızın konumdan türetilmesi; 12 sn güncellenmeyen iz **son konum**
  (veri bloğunda `CST 20s`, kesik çerçeve), 60 sn sonra düşer; 3.000 iz sınırı.
- **Plan eşleştirme**: hava aracının çağrı işareti bir uçuş planıyla eşleşirse iz planın kimliğini, tipini ve
  rotasını alır (plan kaydı değişmez). Eşleşmeyen iz ICAO adresi veya çağrı işaretiyle listelenir, veri bloğunun
  üçüncü satırında SSR kodu (`A7700`) görünür; plan işlemleri (düzenle, rapor, operasyon kaydı) kapalıdır.
- **Uyarılar**: **STCA ÖN UYARI / STCA UYARI** ve ayrım kaybı (meydan çevresinde alçak irtifada bastırılır), saha
  ihlali, NOTAM, **ACİL DURUM** (7500 yasa dışı müdahale, 7600 telsiz arızası, 7700 genel acil durum ve ADS-B acil
  durum alanı; e-posta bildirimi "Acil durum" kategorisinde) ve **GÖZETİM VERİSİ YOK** (10 sn veri gelmezse, en
  üst öncelik, kırmızı durum çubuğu). Gözetim verisinde yakıt ve hava aracının TCAS tavsiyesi bilinmediğinden
  bunlar gösterilmez.
- **Durum çubuğu** kaynağı, iz sayısını ve son verinin yaşını gösterir; kayıttan oynatmada kayıt saatini.
- **Kayıt doğrulama aracı**: `python -m gokvatan.surveillance_check KAYIT --md rapor.md --csv uyarilar.csv`.
  Veri niteliği (mesaj, iz, konum sıklığı, reddedilen konum, kesintiler), acil durum kodları ve verilen her
  uyarı (başlangıç, süre, izler). Sentetik kayıt ayrıca işaretlenir.
- **Örnek kayıt**: `python -m gokvatan.traffic --ornek-kayit ornek.log` alıcısız denemek için dahili uçuşlardan
  sentetik SBS-1 kaydı üretir.
- Emniyet araçları canlı izlerle çalışır: divert alternatifleri izin gerçek konumundan hesaplanır (planı olan
  izde divert plana işlenir), kuş riski ve trafik tablosu canlı izleri kullanır.

### Ölçümler
- Değerlendirme adımı (500 ms'de bir): 100 izde 7 ms, 300 izde 22 ms, 600 izde 51 ms, 1.000 izde 103 ms
  (Python 3.12, tek çekirdek).
- Sentetik 2 dakikalık kayıt (15 iz, 4.140 satır) doğrulama aracında 0,25 sn'de işlenir.

### Belgeler
- `docs/ISTASYON_KURULUM.md`: "Gerçek trafik: ADS-B alıcısı" bölümü (alıcı ayarı, bağlantı denemesi,
  bilgisayar geneli ayar, plan eşleştirme, doğrulama).
- `docs/MIMARI.md` 4.6 gözetim verisi akışı; güven sınırı G8; yapılandırma ve bağımlılık tabloları.
- `docs/TEHDIT_MODELI.md` G8 (ADS-B sahteciliği, bozuk girdi, iz seli, kesinti, yetkisiz kaynak değişikliği).
- `docs/IZLENEBILIRLIK.md`: GZT-01 … GZT-08 ve ARY-07 (85 gereksinim).

### Testler
- `tests/test_adsb.py` (18 test fonksiyonu, 23 test durumu): ayrıştırma, iz birleştirme, yerel TCP sunucusuyla SBS akışı ve kesinti,
  yerel HTTP sunucusuyla aircraft.json ve boyut sınırı, kayıt ve oynatma, ayar, operasyon motorunun canlı izlerle
  eşleştirme / STCA / acil kod / kesinti uyarıları, doğrulama aracı.
- `tests/test_gui.py::test_live_traffic_from_recording`: kayıttan oynatma arayüzde; tüm modüller canlı
  kaynakla açılır; kaynak penceresinden simülasyona dönülür.
- Doğrulama aracının uyarı CSV'si Windows'ta satır aralarına boş satır koyuyordu (`\r\r\n`); Windows CI işi
  yakaladı, giderildi ve testle denetlenir.
- Arayüz testlerinde aralıklı zaman aşımı giderildi (5.3.1'de de vardı, kapsam ölçümü altında yaklaşık iki
  çalıştırmada bir): önceki testlerin Tk nesneleri testin sunucu iş parçacığında çöp toplanınca girişteki bir
  istek 4 sn sınırını aşıyordu. Arayüz testlerinde çöp toplama yalnızca test sonunda, ana iş parçacığında yapılır;
  kapanan pencerenin bekleyen işleri iptal edilir. Uygulama davranışı değişmedi.

### Sınırlar
- Gerçek bir anten ve alıcıyla burada deneme yapılamadı; tüm testler yerel sunucular, sentetik ve elle kurulmuş
  kayıtlarla yapıldı. K-1 için gerçek alıcı kaydı gerekir.
- ADS-B kimlik doğrulamasızdır; tutarlı biçimde uydurulmuş sahte iz ayırt edilemez. Kurumun onaylı gözetim
  verisi (ASTERIX CAT021 / CAT062) bu sürümde yoktur.

## 5.3.1 — Kalite kontrol düzeltmeleri (28.12.2026)

5.3 kalite kontrol raporundaki iki orta önemli düzen bulgusu (A-1, A-2) ve eğitim videoları çekilirken görülen
bir bağlantı hatası giderildi. Veritabanı şeması, sunucu ve kurulum değişmedi; yalnızca istemci güncellenir.
İstemci denetimi `enforce` kipindeyse yeni özet sunucuda onaylanır (`docs/ISTEMCI_KORUMASI.md`).

### Düzeltmeler
- **Bağlantı dönünce açık sayfa yenilenmiyordu.** Sunucuya bir an ulaşılamazken (ör. 4 saniyelik zaman aşımı)
  açılan sayfa eksik okunuyor, bağlantı geri geldiğinde de boş kalıyordu; kullanıcı başka sayfaya geçip dönene
  kadar Emniyet Yönetim Sistemi olay listesi boş görünüyordu. Ana pencere artık bağlantının çevrimdışından
  çevrimiçine dönüşünü izler ve açık sayfayı (ve modül sayaçlarını) yeniden okur. Yazılmakta olan form alanlarına
  dokunulmaz. Test: `test_reconnect_refreshes_open_page` (düzeltme olmadan başarısız olduğu doğrulandı).
- **A-1 — Küçük ekranda konsol düğmeleri görünmüyordu.** Pencerenin iç yüksekliği 800 pikselin altındayken
  (1366×768 ve 1280×720 ekranlar) “Seçili uçuş” panelinin dört işlem düğmesi (Planı düzenle, Operasyon kaydı,
  Rapor, Acil durum / divert) pencerenin dışında kalıyordu. Sol sütun alttan yerleşir: düğmeler ve uçuş
  ayrıntıları her zaman görünür, kısalan trafik listesidir (kaydırılabilir). Ölçüm: 600 ile 1040 piksel arası
  dokuz pencere boyunun hepsinde düğmeler pencere içinde. Önerilen en küçük ekran 1366×768'e indi.
- **A-2 — Harita veri blokları üst üste biniyordu.** Yoğun bölgede bloklar birbirinin, iz sembollerinin ve
  saha / meydan yazılarının üzerine çiziliyordu. Yeni yerleşim:
  - önem sırası: seçili iz, RA / ayrım kaybı / MAYDAY FUEL, TA ve diğer uyarılar, diğerleri, inmiş uçaklar; önce
    yerleşen en iyi yeri alır ve en üstte çizilir;
  - her blok için sembol çevresinde 40 aday konum (8 yön × 5 uzaklık); bedel, yerleşmiş bloklarla, iz
    sembolleriyle ve harita yazılarıyla örtüşme ve ekran dışına taşmadır; uzak bloklar bağlantı çizgisiyle
    sembole bağlanır;
  - blok her çizimde yer değiştirmez (konum değiştirmenin bedeli vardır);
  - operatör bloğu fareyle sürükleyerek taşıyabilir; taşınan blok uçakla birlikte hareket eder ve diğerleri onu
    engel sayar. *Görünüm → Veri bloklarını otomatik yerleştir* taşınan blokları sıfırlar;
  - harita üzerinde tıklamada üstte çizilen blok seçilir.

  Ölçüm (1366×768, 15 iz): bölge görünümünde blok–blok çakışması 4 → 0, bloğun başka sembolü örtmesi 5 → 0,
  bloğun harita yazısına binmesi 9 → 2; 10 izlik yapay yoğun kümede blok–blok 12 → 0, blok–sembol 16 → 0. Çizim
  süresi 2,2 → 5,3 ms (yenileme aralığı 500 ms).

### Testler
- `tests/test_gui.py` 3 → 5 test: bağlantı dönüşünde sayfa yenileme; 1366×700 ve 1280×650 pencerede düğmelerin
  pencere içinde olması, yoğun kümede çakışmasız bloklar, yeniden çizimde sabit konum, blok sürükleme.
- İzlenebilirlik: ARY-04, ARY-05, ARY-06 eklendi (76 gereksinim).

---

## 5.3 — Sertifikasyona hazırlık (28.12.2026)

Yol haritasının 4. aşaması: denetçinin isteyeceği belgeler ve ölçümler. Sertifikasyonun kendisi (kurum /
otorite denetimi) bu projenin dışındadır. 199 test (PostgreSQL ile 234; 3'ü sanal ekranda arayüz testi); her
gönderimde kapsam ölçümü.

**Güncelleme notu (5.2 → 5.3)**: veritabanı şeması ve kurulum değişmedi; sunucu ve istemciler doğrudan
güncellenir.
- İstemci denetimi `enforce` kipindeyse ve `GOKVATAN_MIN_CLIENT` ayarlıysa: önce sunucu güncellenir (kendi
  özetini kendiliğinden onaylar), istasyonlar güncellenince en düşük sürüm `5.3.0` yapılabilir.
- Davranış değişikliği (güvenlik düzeltmeleri, aşağıda): oturum açılmadan kullanılan jeton azami oturum süresi
  dolunca reddedilir; 2 MB'tan büyük parçalı istekler 413 alır. Standart istemcinin davranışı değişmez.

### Belgeler
- `docs/MIMARI.md`: bileşenler, veri modeli ve sunucu şeması, ana akışlar (oturum açma, kayıt ekleme, çevrimdışı,
  dört göz, bildirim), güven sınırları, yapılandırma, kurulum görünümleri, dış bağımlılıklar.
- `docs/TEHDIT_MODELI.md`: güven sınırı başına STRIDE (G1–G7 ve tedarik zinciri); her tehdit için karşı önlem,
  doğrulayan test ve kalan risk. Kalan riskler açıkça yazıldı (ör. çevrimdışı doğrulayıcının kaba kuvvete açık
  olması, veritabanı yöneticisinin zinciri baştan hesaplayabilmesi, hız sınırının süreç başına olması).
- Belge sürüm çakışması için test eklendi (`test_document_version_conflict`).
- `docs/IZLENEBILIRLIK.md`: 73 gereksinim (havacılık hesapları, operasyon, EYS, bildirim, kimlik ve erişim, kayıt
  bütünlüğü, merkezi sunucu, kurulum, arayüz, belgeler) → kod → test; kaynak düzenleme sütunuyla (ICAO Annex 3 /
  6 / 10 / 11 / 15 / 19, Doc 9859, EASA ORO.FTL, SHY-YOLCU). `tests/test_traceability.py` her gönderimde denetler: belgelerdeki her
  test başvurusu ve dosya gerçekten var, `tests/` altındaki her test bir gereksinime bağlı, gereksinim numaraları
  tekil ve her birinin doğrulaması var.
- `docs/TEST_KAPSAMI.md`: satır ve dal kapsamı (SQLite + PostgreSQL + arayüz), grup ve modül tablosu,
  kapsanmayan yolların gerekçesi. Otomatik testte (Linux, Python 3.12) her gönderimde ölçülür; rapor işin özetine
  yazılır, `test-kapsami` iş çıktısında saklanır, grup başına alt sınırın altına düşülürse iş başarısız olur
  (`.github/scripts/kapsam_raporu.py`).

### Testler
- **Arayüz duman testleri** (`tests/test_gui.py`): sanal ekranda her rolde tüm modül sayfaları, gerçek giriş
  penceresiyle oturum açma, ana pencereler ve emniyet araçları; sunucu kipinde giriş, güvenlik merkezindeki
  sunucu durumu ve zincir doğrulaması. Arayüzdeki her yakalanmamış hata testi düşürür. Arayüz kodunun birim
  testi kapsamı %0 iken bu testlerle ölçülebilir hale geldi. Kendi süreçlerinde çalışırlar (`tests/conftest.py`).
- Kapsam incelemesinde test edilmediği görülen yollar için yeni testler: divert sıralamasında meydan havası
  (LIFR, oraj, limit dışı yan rüzgar puanı düşürür), en yakın meydan süzgeci, sunucuda çıkış sonrası / uydurma /
  silinmiş hesaba ait jeton, sunucuda kilit açma / PIN sıfırlama / personelin tüm oturumlarını sonlandırma,
  çevrimdışı kuyrukta başka personel adına yazım, sunucu komut satırı (istasyon, ilk yönetici, doğrulama, durum,
  yedek, geri yükleme), köprünün gövde sınırı ve hatalı istek yanıtları.
- Sürüm tek kaynaktan: `avionics` ve `cockpit_ai` paketlerinde kalan eski `4.0.0` sürüm dizeleri (kullanılmıyordu)
  kaldırıldı; `pyproject.toml` ile `gokvatan/__init__.py` aynı olmalı ve başka pakette ayrı sürüm dizesi
  bulunmamalı (`test_version_has_a_single_source`).
- `test_tamper_signs_reach_the_audit_log` ölçüm aracından bağımsız hale getirildi (kapsam aracı izleyici olarak
  bağlanınca istemci denetimi bunu doğru biçimde "hata ayıklayıcı" işareti saydı).

### Güvenlik düzeltmesi
- **Oturuma bağlanmamış sunucu jetonunun süresi dolmuyordu.** Girişte alınan jeton, istemci oturum açmadan
  (`/v2/session/open`) kullanılırsa azami oturum süresi denetimine girmiyordu; ele geçirilen böyle bir jeton
  çıkış yapılana kadar geçerli kalıyordu. Jeton artık oluşturulmasından itibaren politikadaki azami oturum
  süresi (`session_max_hours`, varsayılan 12 saat) dolunca reddedilir (`session:expired`). Normal kullanımda
  istemci girişten hemen sonra oturum açtığı için davranış değişmez. Tehdit modeli çalışmasında bulundu; yeni
  test: `test_token_expires_even_without_session`.
- **Parçalı aktarımda gövde sınırı atlanıyordu.** 2 MB sınırı yalnızca `Content-Length` başlığına bakıyordu;
  başlıksız parçalı istek (`Transfer-Encoding: chunked`) gövdesi sınırsız belleğe okunuyordu. Kimliği
  doğrulanmamış bir istemci bununla sunucunun belleğini doldurabilirdi (hizmet dışı bırakma). Gövde artık
  okunurken sayılır, sınır aşılınca okuma kesilir ve HTTP 413 döner (`cockpit_ai/server/app.py`, `BodyLimit`).
  Yeni test: `test_chunked_body_is_limited`.

---

## 5.2 — Kurulum ve işletme (28.12.2026)

Yol haritasının 3. aşaması: sunucunun ve istasyonların kurumda kurulabilir, işletilebilir ve her değişiklikte
otomatik denenir hale gelmesi. 182 test (PostgreSQL ile 211); her gönderimde Linux, Windows ve Docker üzerinde
otomatik test.

**Güncelleme notu (5.1 → 5.2)**: veritabanı şeması değişmedi; sunucu ve istemciler doğrudan güncellenir.
- 5.1'de sunucu elle kurulduysa (komut satırından çalıştırma) değişiklik gerekmez; kurulum betiklerine geçmek
  isteğe bağlıdır.
- Linux kurulum betiği sunucuyu `/opt/gokvatan-sunucu` altına kurar (istasyon kurulumu `/opt/gokvatan`). Bu
  sürümün geliştirme ara sürümüyle `/opt/gokvatan` altına sunucu kurulduysa betik yeniden çalıştırılır ve eski
  `/opt/gokvatan` klasörü kaldırılır; veri (`/var/lib/gokvatan`) ve ayarlar (`/etc/gokvatan`) yerinde kalır.
- İstemci denetimi `enforce` kipindeyse: Windows ve Linux kurulumlarının program özeti artık aynıdır (metin
  dosyaları her platformda LF); sunucu kendi özetini kendiliğinden onaylar.

### Docker ile kurulum
- `Dockerfile`: python:3.12-slim tabanlı sunucu imajı; yetkisiz kullanıcı (uid 10001), salt okunur program
  dosyaları, yerleşik sağlık denetimi. İmaj istemcilerle aynı program dosyalarını içerir; istemci denetimi bu
  sürümü kendiliğinden onaylar. Kurumsal TLS denetim vekil sunucusu için kök sertifika derlemeye gizli olarak
  verilebilir (imaja yazılmaz).
- `docker-compose.yml`: sunucu + PostgreSQL 16; veritabanı sağlıklı olmadan sunucu başlamaz, veritabanı dışarıya
  açılmaz, sunucu konteynerinde kök dosya sistemi salt okunur ve tüm Linux yetkileri kaldırılmış. Veriler
  adlandırılmış birimlerde. `.env.example` ayar şablonu (parola ve sertifikalar depoya girmez).
- `/v2/health` veritabanı bağlantısını da yoklar; ulaşılamazsa HTTP 503. Yeni `--healthcheck` komutu.
- Yedek alındığında zamanı sunucuda tutulur (durum ekranı için).
- Komut satırı çıktısı erken kapanan boruya gittiğinde (`--verify | head`) hata yazdırılmaz.
- Kurulum belgesine *Docker ile kurulum* bölümü.

### Hizmet ve istasyon kurulumu
- `deploy/linux/install-server.sh` + `gokvatan-server.service`: `gokvatan` sistem kullanıcısı, salt okunur program,
  ayrı ayar dosyası (parola yalnızca root ve gokvatan'a açık), sıkılaştırılmış systemd birimi, `gokvatan-sunucu`
  yönetim komutu.
- `deploy/windows/install-server.ps1`: NSSM ile Windows hizmeti (LOCAL SERVICE), kısıtlı izinli ayar dosyası,
  günlük döndürme, güvenlik duvarı kuralı, `gokvatan-sunucu.cmd`.
- `deploy/linux/install-client.sh`, `deploy/windows/install-client.ps1`: istasyon kurulumu; salt okunur program
  klasörü (Windows'ta dil bağımsız SID'lerle), Python `-E -s` ile başlatma, kısayol / menü kaydı, sürüm
  güncellemesi, kaldırma.
- **Bilgisayar geneli istasyon ayarı** (`/etc/gokvatan/station.json`, `%ProgramData%\GOKVATAN\station.json`):
  kurulumda yazılır, tüm kullanıcılar için geçerlidir, uygulamadan değiştirilemez. Bozuksa program açılmaz
  (yerel moda düşüp verileri sunucudan ayırmaz).
- Sunucu: `--env-file` / `GOKVATAN_ENV_FILE` ile ayar dosyası.
- `python -E` ile başlatıldığında etkisiz kalan ortam değişkenleri kurcalama işareti sayılmaz.
- Yeni belge `docs/ISTASYON_KURULUM.md`.
- Linux betikleri temiz Ubuntu 24.04 konteynerinde gerçek kurulumla, systemd birimi `systemd-analyze verify`
  ile denendi; Windows betikleri PowerShell ayrıştırıcısıyla denetlendi.
- 3 yeni test.

### Sunucu durumu
- Güvenlik operasyon merkezinde yeni **Sunucu durumu** sekmesi (yalnızca sunucu modunda, `security.manage`):
  sunucu sürümü ve çalışma süresi, veritabanı, kayıt sayıları ve isteğe bağlı zincir doğrulaması, istasyonlar
  (son görülme, açık oturum), son yedek ve yaşı, istemci denetimi kipi, son 24 saatin hatalı giriş / hız sınırı /
  istemci bütünlüğü olayları, şu an engelli kaynaklar, TLS, üst kademeye iletme döngüsü; uyarı satırı.
- `GET /v2/admin/status` (`?verify=true` ile tüm zincirler; denetim kaydına `SERVER_VERIFY`).
- Komut satırında `--status` (zincir doğrulamasıyla birlikte).
- 2 yeni test.

### Otomatik test (GitHub Actions)
- `.github/workflows/test.yml`, her gönderimde:
  - Linux, Python 3.11 / 3.12 / 3.13: tüm testler (sunucu testleri PostgreSQL 16 hizmetiyle de) ve pyflakes;
  - Windows Server, Python 3.12: tüm testler; istasyon kurulumu, NSSM ile sunucu hizmeti, istasyondan oturum
    açma, hizmeti durdurma, kaldırma; dosya izinlerinin (personel yalnızca okur, hizmet hesabı okur) denetimi;
  - Ubuntu 24.04: istasyon ve sunucu kurulumu gerçek systemd ile, TLS ile oturum, `systemd-analyze security`;
  - Windows ve Linux kurulumlarının program özetinin aynı olduğunun denetimi;
  - Docker imajı ve docker compose (PostgreSQL) ile uçtan uca oturum açma.
- Otomatik testin bulduğu ve giderilen hatalar:
  - Linux'ta istasyon ve sunucu aynı klasöre kuruluyordu; istasyon kurulumu sunucu kodunu siliyordu. Sunucu artık
    `/opt/gokvatan-sunucu` altında.
  - Linux istasyon kurulumu `/etc/gokvatan`'ı özyinelemeli root'a veriyordu; aynı bilgisayardaki sunucunun TLS
    anahtarı okunamaz hale geliyordu.
  - Windows'ta izinler dosyalarda boş liste bırakıyordu (`python.exe`, `station.json` erişilemez); izinler artık
    klasörden devralınır.
  - Windows'ta çıktı dosyaya / boruya yönlendirildiğinde Türkçe karakterde çökme (hizmet günlüğü); komut satırı
    çıktısı UTF-8.
  - Windows hizmeti durdurulurken NSSM askıda kalıyordu (çevrimiçi günlük döndürme); kapatıldı, durdurma süreli.
  - Windows'ta kaba dosya zamanı çözünürlüğü yüzünden ayar değişikliği kaçırılabiliyordu; dosya imzası kullanılır.
- `--create-admin --pin-stdin` (otomatik kurulum; kabuk kodlamalarına dayanıklı), NSSM kurulum klasörüne
  kopyalanır, `.gitattributes` (her platformda LF; program özeti Windows ve Linux'ta aynı), pyflakes temiz.

---

## 5.1 — Güvenlik (27.12.2026)

Yol haritasının 2. aşaması: merkezi sunucunun güvenliğini kurumsal düzeye taşıyan beş adım. Hepsi hem SQLite
hem PostgreSQL ile test edildi (toplam 174 test; PostgreSQL ile 202).

**Güncelleme notu (5.0 → 5.1)**: veritabanı şeması değişmedi; sunucu ve istemciler doğrudan güncellenir. Yeni
politika ayarı (*dört göz ilkesi*) varsayılan olarak kapalıdır. İstemci denetimi varsayılan olarak yalnızca
kayıt tutar (`report`); 5.0 istemcileri program özeti göndermediği için *onaysız istemci* olarak kayda geçer,
oturum açabilir. Tüm istasyonlar güncellendikten sonra `GOKVATAN_MIN_CLIENT=5.1.0` önerilir.

### Giriş hız sınırı
- Hesap başına kilitlemeye ek olarak sunucu **istasyon ve ağ adresi başına** hatalı PIN denemelerini ve ağ adresi
  başına **geçersiz istasyon anahtarı** denemelerini sayar. Sınır aşılınca kaynak bir süre engellenir (doğru PIN de
  kabul edilmez), personel kalan süreyi görür, diğer istasyonlar etkilenmez.
- Engel başlangıcı denetim kaydına `LOGIN_RATE_LIMIT` olarak yazılır; tehdit analizinde *Giriş hız sınırı*
  (YÜKSEK) bulgusu olarak görünür.
- Varsayılanlar: istasyon 5 dk'da 10 hata → 5 dk; adres 5 dk'da 20 hata → 10 dk; anahtar 5 dk'da 20 hata → 15 dk.
  `GOKVATAN_LIMIT_STATION|ADDRESS|KEY` ortam değişkenleriyle ayarlanır.
- 3 yeni test.

### E-posta bildirimi sunucuda
- Merkezi sunucu modunda istasyonlar yalnızca bildirim isteği gönderir; alıcıları belirleyen, `BILDIRIM` ve
  gönderim kayıtlarını yazan, e-postayı gönderen sunucudur. İstasyonlar bildirim ve gönderim kaydı yazamaz
  (yalnızca okuma onayı), sahte bildirim kaydı düşülemez.
- E-posta sunucusu ayarı ve parolası yalnızca sunucuda saklanır; *Bildirimler → E-posta sunucusu* sekmesi sunucu
  modunda ayarı sunucuya yazar, parola istasyona geri gelmez. Deneme iletisini sunucu gönderir.
- Onaylanmayan ACİL bildirimleri sunucu dakikada bir denetleyip üst kademeye iletir (istasyonlar kapalı olsa da).
- Bağlantı yokken oluşan bildirim isteği kuyruğa alınır; sonradan `offline` işaretiyle işlenir.
- Personel e-posta adresleri personel yönetimi yetkisi olmayanlara maskeli gönderilir.
- Sunucu süreci istasyon ayarını hiçbir zaman kullanmaz (sunucu bilgisayarı aynı zamanda istasyon olduğunda
  kendine bağlanma hatası giderildi).
- 6 yeni test (toplam 159; PostgreSQL ile 185).

### Dört göz ilkesi
- Yeni politika ayarı (*Erişim politikası → Kritik işlemler*): açıkken rol değişikliği, hesap silme ve erişim
  politikası değişikliği aynı yetkiye sahip ikinci bir personelin sicil + PIN onayıyla yapılır. Onaylayan
  işlemi yapandan farklı olmalıdır; denetim kaydına `approved_by` olarak yazılır. Onay PIN'i doğrulaması normal
  PIN doğrulaması gibi sayılır (`PIN_VERIFY`, amaç `cosign`; hatalı denemeler hesabı kilitleyebilir).
- İlkeyi açmak için politika yetkisine sahip en az iki aktif personel gerekir; kapatmak da onay ister.
- Merkezi sunucu modunda kural sunucuda uygulanır: onaysız istek HTTP 428 alır, istemci onay penceresini açar.
  Eski hesap silme ucu ve genel belge ucu da ilkeyi atlayamaz.
- Arayüz: *İkinci yetkili onayı* penceresi (işlem özeti, onaylayan sicil, PIN).
- Giriş ve kilit ekranında, pencerenin kendi zamanlayıcısı içinde kapanmasından doğan Tk hatası giderildi.
- 5 yeni test (toplam 164; PostgreSQL ile 191).

### Yedekleme ve geri yükleme
- `--backup DOSYA`: sunucu çalışırken tutarlı yedek (zip: belgeler, istasyonlar, tüm kayıtlar; dosya özetleri ve
  zincir başlarıyla). Bozuk zincir yedeklenmez. Dosya yalnızca sahibine okunur yazılır.
- `--check-backup DOSYA`: yedeği geri yüklemeden denetler (özetler ve zincirler).
- `--restore DOSYA`: yalnızca boş veritabanına geri yükler; istasyon anahtarları korunur, `SERVER_RESTORE`
  kaydı yazılır. Yedek veritabanı türünden bağımsızdır: **SQLite → PostgreSQL** geçişi bu yolla yapılır.
- Kurulum belgesine yedekleme ve veri şifreleme (ağ, disk, yedek, PostgreSQL bağlantısı) rehberi eklendi.
- 4 yeni test (biri PostgreSQL ile).

### İstemci koruması
- İstemci oturum açarken sürümünü, **program özetini** (kurulu program dosyalarının SHA-256 özetlerinden) ve
  **kurcalama işaretlerini** (hata ayıklayıcı, kod yükleten Python ortam değişkenleri, kurulum dışından
  yüklenen paket, taban çizgisi sapması) sunucuya bildirir.
- Sunucu: `GOKVATAN_MIN_CLIENT` (eski program oturum açamaz, HTTP 426), `GOKVATAN_CLIENT_CHECK`
  (`report` / `enforce` / `off`), `GOKVATAN_CLIENT_DIGESTS` (ek onaylı özetler). Sapmalar `CLIENT_INTEGRITY`
  olarak kayda geçer (aynı bulgu saatte bir kez), değiştirilmiş program için bilgi güvenliği birimine
  bildirim gider; tehdit analizinde dört yeni bulgu türü.
- `python main.py --client-digest`: kurulumun program özeti ve sıkılaştırma durumu.
- *Program bütünlüğü* sekmesinde *İstemci koruması* bölümü; istasyon ayarındaki *Bağlantıyı sına* eski
  programı önceden bildirir.
- Çekirdek sürücüsü yazılmadı. Yeni belge `docs/ISTEMCI_KORUMASI.md`: katmanlı yaklaşım, AppLocker, WDAC,
  fapolicyd, SELinux, AppArmor, kiosk kurulumu ve bilinen sınırlar.
- 7 yeni test.

---

## 5.0 — Merkezi sunucu: güvenlik kararları sunucuda (27.12.2026)

v4.3–4.6 sunucusu yalnızca bir veri deposuydu: PIN doğrulaması, yetki kontrolü ve kaydın kimin adına yazıldığı
istemcide belirleniyordu. İstasyon anahtarını ele geçiren biri kendini yönetici yapan bir hesap belgesi yazabilir
veya başkası adına kayıt düşebilirdi. 5.0 ile bu kararların tamamı sunucuya taşındı.

### Sunucu
- Yeni sunucu: **FastAPI + SQLAlchemy**, üretimde **PostgreSQL**, deneme / küçük kurulumda SQLite. API sürümü 2
  (`/v2/...`). 4.x sunucusu ve 4.x istasyonları 5.0 ile birlikte çalışmaz; sunucu ve istasyonlar birlikte
  güncellenir. 4.x sunucusunun verileri `--import-v4` ile aktarılır: hesaplar (PIN'ler dahil), politika,
  bildirim kuralları, tüm kayıtlar ve istasyonlar; istasyon anahtarları değişmez.
- **Kimlik doğrulama sunucuda**: giriş, PIN doğrulama (kilit açma, PIN değiştirme, vardiya devri), hatalı deneme
  sayacı ve hesap kilitleme. Kilit tüm istasyonlarda geçerlidir.
- **Personel jetonu**: girişte verilir, yalnızca özeti saklanır, o istasyona ve oturuma bağlıdır. Oturum
  sonlandırma, hesap askıya alma, silme veya istasyon anahtarı iptali jetonu anında geçersiz kılar. Personelin
  rolü her istekte sunucudan okunur.
- **Yetki sunucuda** (`cockpit_ai/server/rules.py`): her belge ve kayıt türü için okuma / yazma kuralları. Yetkisi
  olmayan personel denetim ve görüşme kayıtlarında yalnızca kendi kayıtlarını görür; NOTAM yetkisi olmayan
  NOTAM kaydı okuyamaz. Hesap ve oturum belgeleri yalnızca kendi uçlarından değiştirilebilir.
- **Kayıt sahipliği**: sunucu her kayda doğrulanmış personeli (`by`) ve istasyonu ekler; başkası adına kayıt,
  sahte zincir alanları ve oturumsuz personel kaydı reddedilir. İstisnalar: istasyonun `system` / `bridge`
  kayıtları, anonim emniyet bildirimi (istasyon da eklenmez).
- **PIN özeti istemciye gönderilmez**; eski sürümden kalan önbellek ilk açılışta temizlenir.
- Politika ve bildirim kuralı değişikliği denetim kaydını sunucu yazar (değişen alanlarla).
- Kayıt zinciri sunucuda satır kilidiyle hesaplanır; zincir başı ayrıca tutulur, sondan kayıt silinmesi de
  doğrulamada yakalanır. Zincir doğrulaması sunucuda yapılır (istemci yalnızca görebildiği kayıtları alır).
- Komut satırı: `--import-v4` (4.x sunucusundan geçiş; aynı veritabanı dosyasında eski veri varsa sunucu
  açılışta bunu bildirir), `--create-admin` (ilk yönetici, PIN ekranda görünmez), `--verify` (tüm zincirler; bozuksa çıkış
  kodu 1), `--remove-station` açık oturumları da kapatır. Sunucu açılış / kapanışı denetim kaydına yazılır.
- Güvenlik başlıkları (`Cache-Control: no-store`, `nosniff`), 2 MB istek sınırı, tek tip hata yanıtları.

### Çevrimdışı çalışma
- Kuyruktan gelen kayıtlar `offline: true` ile kabul edilir. Kayıt, sunucunun açtığı bir oturum sırasında
  yazıldıysa personel `by` alanına yazılır; değilse `claimed_by` + `unverified: true` ile saklanır.
  Sunucunun kalıcı olarak reddettiği kayıtlar `gonderilemedi.jsonl` dosyasına ayrılır.
- **Çevrimdışı giriş** yalnızca bu istasyonda son N saatte çevrimiçi giriş yapmış personel için (yeni politika
  ayarı `offline_login_hours`, varsayılan 12, 0 = kapalı). İstasyonda PIN özeti değil, ayrı bir doğrulayıcı
  tutulur; yerel kilitleme uygulanır; giriş ve başarısız denemeler bağlantı gelince denetim kaydına düşer.

### Arayüz
- Durum şeridi: *oturum sonlandırıldı*, *çevrimdışı oturum* durumları.
- İstasyon ayar ekranındaki *Bağlantıyı sına*, sunucudaki istasyon adını ve hesap olup olmadığını gösterir.
- İlk kurulum ekranı sunucu modunda bunu belirtir; sol alt bilgi alanında sunucudaki istasyon adı gösterilir.

### Kurulum ve test
- `requirements-server.txt` (yalnızca sunucu bilgisayarında), `docs/SUNUCU_KURULUM.md` (PostgreSQL, HTTPS,
  istasyon tanımlama, yedekleme, yetki tablosu), `docs/YOL_HARITASI.md`.
- `tests/test_server.py` yeniden yazıldı: 23 test; SQLite ile, `GOKVATAN_TEST_PG` verilirse PostgreSQL ile de
  çalışır. Toplam **150** test (PostgreSQL ile 171).

---

## 4.6.1 — Açılış animasyonu (27.12.2026)

- Program açılırken, giriş ekranından önce **Quinta Software** açılış animasyonu (5,5 sn, sesli) oynatılır.
  Animasyon ekranın ortasında, videonun zemin rengiyle tam ekran gösterilir.
- **Tıklama veya herhangi bir tuşla** hemen geçilir; en geç 8 saniyede giriş ekranına geçilir. Dosya yoksa veya
  açılamazsa program animasyonsuz açılır.
- **Dosya → Açılış animasyonu…** (Sistem Yöneticisi): animasyonu ve sesini açma / kapama, *Şimdi oynat*.
  Ayar istasyona özeldir (`config/acilis.json`), değişiklik denetim kaydına (`INTRO_SETTINGS`) yazılır.
  `python main.py --animasyonsuz` ile tek seferlik kapatılır.
- Quinta Software logosu koyu temaya uyarlandı; giriş penceresinin altında, oturum açılmamış ekranda ve
  *GÖKVATAN hakkında* penceresinde ("Geliştiren: Quinta Software") gösterilir.
- Animasyon programa gömülü biçimde (`gokvatan/assets/intro.webp`, 1280×720, 30 kare/sn) ve ses ayrı dosyada
  (`intro.wav`) tutulur; ek kütüphane gerekmez (Pillow yeterli).
- 4 yeni test (toplam **135**).

---

## 4.6 — NOTAM, otomatik yazdırma (27.12.2026)

### NOTAM içe aktarma
GÖKVATAN NOTAM yayımlamaz; NOTAM'lar AIS (Türkiye'de DHMİ NOTAM ofisi) tarafından yayımlanır. Program yayımlanmış
NOTAM'ları içe aktarır, çözümler ve operasyona yansıtır.

- **Yeni modül: NOTAM** (OPERASYON grubu). Yeni izinler: `notam.view` (Sistem Yöneticisi, Harekât, Kaptan, Kule,
  Teknik, Emniyet Yöneticisi) ve `notam.manage` (Sistem Yöneticisi, Harekât: içe aktarma ve elle iptal).
- **ICAO biçimi çözümleme**: başlık (NOTAMN / NOTAMR / NOTAMC), Q satırı (FIR, Q kodu, trafik, kapsam, alt / üst
  limit, koordinat, yarıçap), A) yer, B) / C) geçerlilik (PERM, EST), D) günlük saat, E) metin, F) / G) limit
  (SFC, FL, ft, m). Q kodu Türkçeye çevrilir (ör. QRTCA → "Geçici kısıtlı saha faal", QFALC → "Meydan kapalı").
- **Üç içe aktarma yolu**: metni yapıştırma (ön izlemeyle), .txt dosyası seçme ve **NOTAM gelen klasörü**
  (`GOKVATAN/notam_gelen`): AIS'ten otomatik aktarım bu klasöre dosya bıraktığında program dakikada bir denetler,
  içe aktarır, dosyayı `islenen` (okunamazsa `hatali`) klasörüne taşır ve sağ altta bilgi verir.
- NOTAMR eski NOTAM'ın yerine geçer, NOTAMC iptal eder; aynı NOTAM ikinci kez aktarılmaz. NOTAMC henüz gelmediyse
  gerekçeyle **elle iptal** yapılabilir. Tüm işlemler hash zincirli `notam` kaydına eklenir.
- **Haritaya yansıma**: koordinatlı saha NOTAM'ları (kısıtlı / tehlikeli / yasak saha, tatbikat, atış, İHA,
  paraşüt vb.) konsolda mor daire olarak çizilir; geçerlilik süresi ve D) alanındaki günlük saat (UTC) uygulanır.
  Trafik izleme (saha ihlali / "sahaya N dk" uyarısı), rota önerisi ve rota denetimi bu sahaları da kullanır.
- **Divert hesabına yansıma**: NOTAM ile kapanan meydan listeden çıkar, kapanan pist kullanılabilir pist
  uzunluğundan düşülür, ILS / GP / LOC arızası not olarak yazılır.
- **Uyarı**: varış meydanı NOTAM ile kapalı olan uçuş için konsolda "NOTAM" uyarısı.
- **Uçuş brifingi** (uçuş öncesi bilgi bülteni): kalkış, varış, rota koridoru (±25 NM) ve FIR geneli NOTAM'lar;
  PDF olarak yazdırılır.
- **Vardiya devri**: "NOTAM değişiklikleri" bölümü (vardiyada gelenler, 8 saat içinde süresi dolanlar).
- **Genel bakış**: "Yürürlükte NOTAM" kutucuğu (kapalı meydanlar) ve son olaylarda yeni NOTAM'lar.

### Otomatik yazdırma
- Programın ürettiği her PDF (uçuş raporu, kapanış raporu, vardiya devir tutanağı, emniyet olay inceleme raporu,
  emniyet performans raporu, NOTAM bülteni) **otomatik yazdırılır**: önce **ağa bağlı yazıcı**, ağ yazıcısı yoksa
  veya yanıt vermezse **USB yazıcı**; ikisi de yoksa belge rapor klasörüne kaydedilir ve uygulama içinde
  **"Yazdırılamadı"** bildirimi gösterilir (Yeniden dene / Belgeyi aç / Klasörü aç).
- Yazıcılar işletim sisteminden bulunur (Windows: yazıcı listesi ve bağlantı noktası; Linux / macOS: CUPS).
  PDF / XPS / OneNote / Faks gibi sanal yazıcılar kullanılmaz. Çevrimdışı yazıcı sona alınır.
- **Dosya → Yazıcı ayarları…**: bulunan yazıcılar, bağlantı türü, durum ve deneme sırası; otomatik yazdırmayı
  açma / kapama, tercih edilen yazıcı, kopya sayısı, deneme sayfası. Ayar istasyona özeldir.
- Her yazdırma denemesi `yazdirma_kayitlari.txt` dosyasına ve denetim kaydına (`PRINT`) yazılır.

### Arayüz
- Sağ altta beliren **bildirim kutuları** (yazdırma sonucu, NOTAM aktarımı); başarılı olanlar kendiliğinden kapanır,
  "yazdırılamadı" bildirimi kapatılana kadar kalır.
- Sol menünün altında **yazıcı durumu** (tıklanınca yazıcı ayarları açılır).
- Genel bakışta tarih satırı gün ve ay adıyla; yeni **Yazıcı** ve **Yürürlükte NOTAM** kutucukları.
- Durum çubuğunda NOTAM sahası sayısı; NOTAM uyarı rengi.
- Uçuş raporu oluşturulunca açılan "Rapor açılsın mı?" sorusu kaldırıldı; belge yazdırılır ve bildirimden açılabilir.
- 18 yeni test (toplam **131**).

---

## 4.5 — Emniyet Yönetim Sistemi (27.12.2026)

ICAO Annex 19 ve Doc 9859 (Safety Management Manual) esas alınarak havalimanı / işletici emniyet yönetim sistemi
(EYS, İngilizce SMS) eklendi. Olay bildiriminden kapanışa kadar tüm süreç tek modülde ve değiştirilemez kayıtta.

- **Yeni modül: Emniyet yönetim sistemi** (sol menüde EMNİYET YÖNETİMİ). Tüm roller erişir.
- **Yeni rol: Emniyet Yöneticisi** (`safety`): olay inceleme, risk değerlendirme, faaliyet atama ve raporlar;
  ayrıca konsol, emniyet merkezi, acil durum ve operasyon kayıtlarını görür. Girişte doğrudan EYS'ye düşer.
- **Yeni izinler**: `sms.report` (tüm roller: bildirim yapma, kendi bildirimlerini ve atanan faaliyetleri izleme),
  `sms.manage` (Emniyet Yöneticisi ve Sistem Yöneticisi).
- **Olay bildir**: olay zamanı, yer, kategori (pist ihlali, ayrım kaybı, TCAS RA, kuş çarpması, FOD, apron,
  yakıt, teknik arıza, hava durumu, altyapı / ILS, insan faktörleri, iletişim vb. 16 kategori), ilgili uçuş,
  kısa başlık, açıklama, alınan ilk önlem. Bildirim numarası verilir (EYS-YYAA-XXXX).
- **Anonim bildirim**: işaretlenirse kayda ad, sicil, rol ve istasyon yazılmaz; merkezi sunucu da bu kayda istasyon
  adı eklemez, e-posta bildiriminde de kimlik yer almaz. Takip bildirim numarasıyla yapılır.
- **Adil kültür** notu (Annex 19, Ek 3): bildirimler cezalandırma amacıyla kullanılmaz.
- **Risk değerlendirmesi**: ICAO 5x5 matrisi (olasılık 1–5 × şiddet A–E) üzerinde hücre seçilerek yapılır;
  tehlike tanımı ve katkıda bulunan etkenler girilir. Sonuç: kabul edilemez / tolere edilebilir / kabul edilebilir.
  Kabul edilemez risk **ACİL** e-posta bildirimi üretir ve onaylanmazsa üst kademeye iletilir.
- **Düzeltici / önleyici faaliyetler**: sorumlu personel ve son tarihle atanır. Sorumlu, kendi ekranından
  "tamamlandı" bildirir (açıklama zorunlu); Emniyet Yöneticisi gerekçeyle iptal edebilir. Süresi geçen faaliyet
  için günde bir kez bildirim gider; sol menüde atanan faaliyet sayısı görünür.
- **Kapanış kuralları**: risk değerlendirilmeden, açık faaliyet varken veya ilk risk kabul edilebilir değilken
  faaliyet sonrası (artık) risk değerlendirilmeden olay kapatılamaz; artık risk hâlâ kabul edilemezse kapatılamaz.
  Kapsam dışı bırakma ve yeniden açma gerekçe ister.
- **Olay kayıtları** ekranı: durum, risk ve metin filtresi; olayın tüm bilgisi, risk geçmişi, faaliyetleri,
  inceleme notları, kapanış engelleri ve tarihçesi tek görünümde.
- **Risk ve göstergeler** (emniyet performans göstergeleri, SPI): açık olay, değerlendirilmemiş olay, kabul
  edilemez risk, gecikmiş faaliyet, 10 gün içinde değerlendirme oranı, ortalama kapanış süresi; risk matrisi ısı
  haritası (açık olayların güncel riski / dönemdeki olayların ilk riski), son 12 ayın aylık bildirim grafiği,
  kategori dağılımı.
- **PDF raporlar**: olay inceleme raporu (bildirim, risk, matris, faaliyetler, notlar, tarihçe) ve 3 / 6 / 12
  aylık **emniyet performans raporu**.
- **Kayıt merkezi → Acil durum kayıtları**: "Emniyet bildirimi oluştur…" ile seçili TCAS RA, ayrım kaybı, yakıt
  acil durumu vb. kayıttan ön doldurulmuş bildirim açılır.
- **Genel bakış**: Emniyet Yöneticisine açık olay kutucuğu, diğer personele kendisine atanan faaliyet kutucuğu;
  son olaylar akışında yeni emniyet bildirimleri.
- **Bildirim kuralları**: üç yeni olay türü (emniyet olay bildirimi, kabul edilemez risk, süresi geçen faaliyet)
  ve yeni rol sütunu. Rol ve yetki matrisi başlıkları kısaltıldı, sekiz rol sığacak şekilde düzenlendi.
- Tüm adımlar hash zincirli yeni `sms` kaydına eklenir (`emniyet_yonetimi.jsonl`; sunucu modunda ortak).
  Olayın güncel durumu bu adımlardan türetilir; hiçbir kayıt sonradan değiştirilmez.
- 10 yeni test (toplam **113**).

---

## 4.4 — E-posta ile olay bildirimi (19.12.2026)

SMS yerine e-posta seçildi: kurumun mevcut e-posta sunucusu (Exchange / Microsoft 365, Google Workspace veya kurum
içi SMTP) kullanılır, ek ücret veya operatör anlaşması gerekmez.

- **Yeni Bildirimler modülü** (KAYIT VE GÖZETİM): herkes kendisine ve rolüne gelen bildirimleri görür ve
  "Gördüm, onaylıyorum" ile onaylar; sol menüde onay bekleyen bildirim sayacı (ACİL varsa kırmızı).
- **Bildirim üreten olaylar**: acil durum bildirimi, MINIMUM / MAYDAY FUEL, TCAS RA ve ayrım kaybı, divert kararı,
  kısıtlı saha ihlali, hesap kilitlenmesi, program bütünlüğü bozulması, istasyon veri deposu değişikliği,
  vardiya devri (varsayılan kapalı). İleti; uçuş, rota, seviye, ayrıntı, istasyon ve referans numarası içerir.
- **Bildirim kuralları** (yalnızca Sistem Yöneticisi, yeni `notify.manage` izni): her olay türü için aç / kapat,
  hangi rollere gideceği, ek adresler (ör. itfaiye, sağlık birimi), üst kademeye iletilip iletilmeyeceği;
  her satırda "e-postası tanımlı personel / toplam" göstergesi. Kurallar tüm istasyonlarda ortaktır.
- **Onay takibi ve üst kademeye iletme**: ACİL bildirim belirlenen sürede (varsayılan 5 dk) kimse tarafından
  onaylanmazsa üst kademe rollerine (varsayılan Sistem Yöneticisi) "ONAYLANMADI" başlığıyla bir kez iletilir.
- **Tekrar engelleme**: aynı olay belirlenen süre (varsayılan 15 dk) içinde tekrar gönderilmez; birden fazla
  istasyon aynı uyarıyı görse de tek ileti gider.
- **Kayıt**: her bildirim, gönderim sonucu, onay ve yükseltme hash zincirli bildirim kaydına yazılır
  ("kime, ne zaman haber verildi, kim gördü" sorusunun cevabı). Gönderilemeyen ileti hata nedeniyle görünür.
- **E-posta sunucusu ayarı**: sunucu, port, STARTTLS / SSL, kullanıcı, parola, gönderen; deneme iletisi gönderme.
  Parola yalnızca o istasyonda, yalnızca sahibine okunur dosyada tutulur; merkezi sunucuya ve denetim kaydına
  yazılmaz. Şifresiz bağlantıda uyarı verilir.
- **Gizlilik**: alıcılar birbirini görmez (gizli alıcı); denetim kaydında e-posta adresleri maskelenir
  (a***@kurum.gov.tr).
- **Personel ve erişim**: personele kurumsal e-posta alanı (yeni personel formunda ve "E-posta adresi…" düğmesi),
  listede e-posta sütunu.
- Arayüz ve operasyon döngüsü e-posta sunucusunu hiçbir zaman beklemez (gönderim arka planda yapılır).
- Bildirim kuralları ve e-posta sunucusu değişiklikleri denetim kaydına, tehdit analizine ve genel bakış olay
  akışına düşer.
- 8 yeni test (toplam **103**).

---

## 4.3 — Merkezi sunucu ve vardiya devri (19.12.2026)

### Merkezi sunucu: birden fazla istasyon aynı veriyle çalışır
- **Yeni `gokvatan_server.py`**: havalimanı iç ağında tek bilgisayarda çalışan ortak veri sunucusu (SQLite, WAL).
  Komutlar: `--add-station`, `--remove-station`, `--list-stations`, `--import-local`, `--host/--port`, `--cert/--key`.
- **Paylaşılan veriler**: personel hesapları, açık oturumlar, erişim politikası; denetim, görüşme, operasyon ve
  vardiya devri kayıtları. Kule, harekât, yer hizmetleri ve güvenlik birimi aynı kaydı görür.
- **Tutarlılık**: hesaplar / oturumlar / politika sürüm numaralı belgelerdir; iki istasyon aynı anda değiştirirse
  işlem güncel sürüm üzerinden otomatik tekrarlanır, hiçbir değişiklik ezilmez.
- **Zincir sunucuda**: kayıtların hash zincirini sunucu hesaplar ve her kayda gönderen istasyonun adını ekler;
  istasyonlar zinciri bozamaz.
- **İstasyon anahtarları**: her istasyonun ayrı anahtarı vardır; sunucuda yalnızca SHA-256 özeti tutulur.
  Çalınan veya emekliye ayrılan istasyon tek komutla devre dışı bırakılır, o istasyondan oturum açılamaz.
- **TLS** (en az 1.2) desteği, istek boyutu sınırı, belge / kayıt adlarının sabit listeden seçilmesi.
- **Bağlantı kesildiğinde çalışmaya devam**: giriş son bilinen hesap kopyasıyla doğrulanır (`OFFLINE_AUTH`),
  yeni kayıtlar istasyonda kuyruğa alınır ve bağlantı gelince sırasıyla gönderilir; arayüz hiçbir zaman donmaz
  (yeniden bağlanma arka planda yoklanır). Hesap ve politika değişiklikleri bağlantı gelene kadar engellenir.
- **İstasyon ve sunucu bağlantısı ekranı** (Dosya menüsü; yalnızca Sistem Yöneticisi / güvenlik yetkisi) ve
  oturum açmadan `python main.py --istasyon`: mod seçimi, sunucu adresi, anahtar, kök sertifika, *Bağlantıyı sına*.
  Şifrelenmemiş (http) bağlantıda uyarı verir.
- **Üst şeritte bağlantı göstergesi**: *Yerel mod · Sunucu: bağlı · Sunucu: eşitleniyor (N) · Sunucu: çevrimdışı —
  N kayıt bekliyor · Sunucu: anahtar reddedildi*.
- Güvenlik merkezine **Veri deposu** göstergesi; tehdit analizine **Veri deposu değişikliği** (ORTA) ve
  **Çevrimdışı giriş** (BİLGİ) kuralları; istasyon ayarı değişikliği denetim kaydına `STATION_CONFIG` olarak yazılır.
- Altyapı: tüm kayıt / hesap / oturum / politika kodu ortak `cockpit_ai/store.py` katmanına taşındı
  (`LocalStore` yerel dosya, `RemoteStore` sunucu). Yerel modda dosya yerleri ve biçimleri v4.2 ile aynıdır.

### Vardiya devir teslimi
- Yeni **Vardiya devri** modülü (KAYIT VE GÖZETİM grubu), tüm roller için `shift.handover` izni; tüm rollerin
  devirlerini görme `records.handover` (yalnızca Sistem Yöneticisi).
- **Otomatik durum özeti**, rolün yetkili olduğu kaynaklardan, bu rolün son devrinden (yoksa son 8 saatten) bu yana:
  aktif uyarılar, etkin hava sahası kısıtlamaları, vardiya içindeki acil durumlar, rötarlı / olağan dışı uçuşlar,
  öncelikli ve acil görüşmeler, güvenlik bulguları.
- Devreden **notu** ve **devam eden işler** listesi.
- **Devralanın onayı**: devralan aynı rolde olmalı ve kendi sicil no + PIN'iyle doğrular; kendine devir, farklı
  rol ve hatalı PIN reddedilir (`HANDOVER_REFUSED`). Hatalı PIN normal giriş gibi kilit sayacına işler.
- Devir **hash zincirli** ayrı kayda yazılır, denetim kaydına `HANDOVER_SIGNED` düşer; merkezi sunucu modunda tüm
  istasyonlar görür.
- **PDF tutanak**: belge numaralı, A4, devir bilgileri, not, işler, her özet bölümü tablo halinde, imza alanları.
- **Devir geçmişi** sekmesi: personel kendi rolünün, yönetici tüm rollerin devirlerini görür; ayrıntı görünümü
  ve tutanağı yeniden açma. Genel bakışa ve güvenlik merkezine *Son vardiya devri* göstergesi.
- Devir tamamlanınca devredenin oturumunu kapatma önerisi.

### Diğer
- VS Code'a *Merkezi Sunucu* ve *İstasyon / Sunucu Bağlantı Ayarı* çalıştırma ayarları.
- Genel bakış olay akışına vardiya devri ve istasyon ayarı olayları.
- Yeni testler: sunucu (anahtar reddi, belge çakışması, sunucu tarafı zincir, istasyonlar arası ortak hesap,
  çevrimdışı kuyruk ve gönderim, yerel veriyi aktarma) ve vardiya devri (rol kapsamı, PIN onayı, görünürlük, PDF).
  Toplam **95 test**.

---

## 4.2 — Rol tabanlı modüller, kayıt ve güvenlik merkezleri (18.12.2026)

### Rol tabanlı çalışma alanı
- Girişten sonra üst şerit + sol gezinme çubuğu + modüller. Sistem Yöneticisi haritaya değil **Genel bakış**
  sayfasına düşer; diğer roller kendi ana modülleriyle açılır (kontrolör ve kaptan konsol, siber güvenlik
  güvenlik merkezi, teknik ekip teknik modül, yer hizmetleri yer hizmetleri modülü).
- Herkes yalnızca sicil numarasına tanımlı rolün izin verdiği modülleri görür. Modüller arası Ctrl+1…9.
- **Genel bakış**: role göre göstergeler, erişilebilir modül kartları, son olaylar, önceki giriş bilgisi ve arada
  yapılan başarısız denemeler.

### Kayıt merkezi
- **Personel girişleri** (başarılı / başarısız, kilitlenme, çıkış, uzaktan sonlandırma, ekran kilidi; istasyon ve
  gerekçesiyle), **acil durum kayıtları** (acil bildirim, divert, TCAS RA, ayrım kaybı, MINIMUM / MAYDAY FUEL,
  acil görüşmeler), **görüşme kayıtları**, **operasyon kaydı**, **asistan sorguları**, **denetim kaydı**.
- **Görüşme kaydı**: telsiz, telefon, dahili hat, yüz yüze, e-posta, datalink; kanal, yön, karşı taraf, uçuş, konu,
  özet, öncelik. Ayrı hash zincirli dosya; personel kendi kayıtlarını, yönetici herkesinkini görür. Ctrl+G.
- Dönem, olay türü ve metin filtresi; CSV dışa aktarım (her dışa aktarım denetime yazılır).

### Güvenlik operasyon merkezi (siber güvenlik rolü + yönetici)
- **Durum** ve **tehdit analizi**: kaba kuvvet, sicil taraması, hesap kilitlenmesi, yetkisiz istasyon, mesai dışı
  giriş, yeni istasyon, köprü erişim reddi, yetki yükseltme, yapılandırma değişikliği, kayıt ve program bütünlüğü.
- **Oturumlar ve hesaplar**: tüm açık oturumlar, gerekçeli uzaktan sonlandırma, kilit kaldırma, hesabı askıya alma.
- **Köprü güvenlik duvarı**: IP izin listesi, uç nokta aç / kapat, dakikalık istek sınırı, acil kilit, token
  yenileme (parmak iziyle), reddedilen istekler.
- **Erişim politikası**: hatalı deneme sınırı, kilit süresi, PIN geçerlilik süresi, ekran kilidi süresi, azami
  oturum süresi, mesai dışı saatler, oturum açılabilecek istasyonlar.
- **Program bütünlüğü**: dosyaların SHA-256 taban çizgisi; değişen / eklenen / silinen dosya tespiti.
- **Yetki matrisi** görünümü. Siber güvenlik rolü personel açamaz, rol / PIN atayamaz, operasyon verisini göremez.

### Oturum güvenliği
- Her oturum istasyon adıyla kaydedilir, 15 sn'de bir doğrulanır; uzaktan sonlandırılan veya süresi dolan oturum
  kapanır. İşlem yapılmazsa **ekran kilidi** (Ctrl+L ile elle), kilitliyken pencereler gizlenir, izleme sürer.
- Yöneticinin verdiği geçici PIN ilk girişte değiştirilmeden oturum açılamaz; PIN ömrü dolunca değişiklik zorunlu.
- Rol değiştiğinde personelin açık oturumları kapatılır. **Personel ve erişim** modülü ana uygulamaya gömüldü.
- 18 yeni test (toplam 84).

---

## 4.1 — Arayüz baştan tasarlandı (18.12.2026)

- "Yapay zekâ ile yapılmış" görüntüsü kaldırıldı: giriş / tanıtım kartları, dil düğmeleri, radar süpürmesi,
  emojiler ve renkli dekorlar çıkarıldı; tüm pencereler ortak koyu gri, sade bir temayla yeniden yazıldı.
- **ATC tarzı harita**: çevrimdışı Natural Earth vektör haritası (internet gerekmez), enlem / boylam ızgarası,
  gerçek yönünde pistler, ICAO kodları, dikey limitli kısıtlı sahalar, kuş göç koridorları; kare iz sembolü,
  2 dk hız vektörü, iz geçmişi, çakışmayan üç satırlı veri blokları; TA / RA / yakıt / saha etiketleri.
- **Konsol düzeni**: menü çubuğu, klavye kısayolları, kategori filtresi, UTC saat, trafik listesi, seçili uçuş
  paneli, aktif uyarılar, operasyon kaydı, durum çubuğu; sağ tık işlem menüsü.
- Kod `gokvatan/` paketine bölündü (`config`, `models`, `ops`, `reporting`, `passenger`, `mapdata`, `sound`,
  `ui/`); `main.py` ince giriş noktası oldu. Arayüzsüz, test edilebilir `OpsEngine`.
- Haritaya yetkisi olmayan roller için çalışma alanları: motor izleme, SHY-YOLCU yolcu hakları hesaplayıcısı,
  denetim kaydı.
- Belge numaralı, sayfa numaralı, Türkçe karakterli **PDF uçuş operasyon raporu**.
- Personel sicil numarası ile ilk yönetici kurulumu ve personel ekleme akışı netleştirildi. 66 test.

---

## 4.0 — Havacılık çekirdeği ve güvenli erişim (18.12.2026)

### `avionics/` — arayüzden bağımsız, test edilmiş hesap çekirdeği
- **Çarpışma önleme**: STCA + TCAS-II mantığı (CPA, *tau*, irtifaya göre TA / RA eşikleri, koordineli TIRMAN /
  ALÇAL tavsiyesi, pilot tepkisi ve "clear of conflict" sonrası seviyeye dönüş).
- **Yakıt**: ICAO Annex 6 yakıt planı (taksi, trip, %5 contingency, alternatif, final rezerv) ve uçuş içi
  MINIMUM FUEL / MAYDAY FUEL izleme.
- **Rota**: OSRM'nin kara yolu profili yerine A* havacılık rotalayıcısı (NOTAM sahalarından tamponlu kaçınma,
  kuş koridoru cezası, seyir seviyesi rüzgarı).
- **Hava sahası**: bacak (segment) bazlı ihlal kontrolü, alt / üst limit ve aktiflik saatleri, erken uyarı.
- **Acil durum divert danışmanı**: pist uzunluğu, yakıt, METAR, yan rüzgar ve acil durum türüne göre puanlama.
- **METAR çözümleme**: uçuş kategorisi, pist bazında karşı / yan rüzgar, yoğunluk irtifası, oraj / buzlanma.
- **Kuş çarpması riski**, **EASA FTL** ekip görev süresi, **motor trend izleme**, **kinematik uçuş simülasyonu**.

### `cockpit_ai/` — eksik olan paket yazıldı
- Sicil no + PIN (PBKDF2-SHA256), hatalı denemede kilit, rol tabanlı yetki (RBAC).
- Hash zincirli, kurcalanmaya dayanıklı denetim kaydı.
- Rol farkındalıklı operasyon asistanı (sayısal sonuçlar `avionics` ile deterministik), personel yönetim paneli
  (arayüz + komut satırı), token korumalı localhost köprüsü (EFB / tablet API'si).

### v3.3 hataları
- Sol paneldeki dil düğmelerinin tıklama alanı 30 px kayıktı; CockpitAI düğmesi kartlarla üst üste biniyordu;
  asistandaki `CLOSED_ZONES` hatası; GV-217 uçuşunda Balıkesir yerine Batman (`BAL`) kodu.

### Proje
- VS Code projesi: çalıştırma / hata ayıklama ayarları, görevler, test gezgini, önerilen eklentiler;
  `requirements.txt`, `pyproject.toml`, README, 52 test.
