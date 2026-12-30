<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/marka/gokvatan-turkce-koyu-zemin.svg">
  <img src="docs/marka/gokvatan-turkce-acik-zemin.svg" alt="GÖKVATAN Uçuş Emniyet Sistemleri" width="460">
</picture>

# GÖKVATAN v5.6 — Uçuş Operasyon ve Emniyet Karar Destek Sistemi

[![Testler](https://github.com/YigitMertoglu/YigitMertoglu/actions/workflows/test.yml/badge.svg)](https://github.com/YigitMertoglu/YigitMertoglu/actions/workflows/test.yml)

GÖKVATAN, Türkiye hava sahasındaki askerî, kargo, yolcu ve sivil uçuşları canlı radar üzerinde izleyen,
rota ve yakıt planlayan ve uçuş emniyeti için karar desteği veren bir masaüstü uygulamasıdır.
v4.0 ile v3.3'ün görsel radarı korunmuş, altına test edilmiş bir **havacılık hesap çekirdeği (`avionics/`)**
ve **güvenli erişim / yapay zekâ katmanı (`cockpit_ai/`)** eklenmiştir.

v4.3 ile birden fazla istasyonun aynı hesapları, oturumları ve kayıtları paylaştığı **merkezi sunucu** ve
PIN onaylı **vardiya devir teslimi**, v4.4 ile kritik olaylarda **e-posta bildirimi**, v4.5 ile ICAO Annex 19'a
dayalı **Emniyet Yönetim Sistemi** (olay bildirimi, risk matrisi, düzeltici faaliyet, emniyet göstergeleri),
v4.6 ile **NOTAM içe aktarma** ve **otomatik yazdırma** (ağ → USB → kaydet) eklenmiştir. v5.0 ile merkezi sunucu
yeniden yazılmıştır: PIN doğrulama, oturum, yetki ve kayıt sahipliği artık **sunucuda** denetlenir
(FastAPI + PostgreSQL). v5.1 ile giriş hız sınırı, dört göz ilkesi, sunucu yedeği ve istemci denetimi; v5.2 ile
Docker, Linux / Windows hizmet ve istasyon kurulum betikleri, sunucu durumu ekranı ve her değişiklikte Linux,
Windows ve Docker üzerinde otomatik test eklenmiştir. v5.3 ile sertifikasyona hazırlık belgeleri yazılmıştır:
mimari (`docs/MIMARI.md`), tehdit modeli (`docs/TEHDIT_MODELI.md`), gereksinim izlenebilirliği
(`docs/IZLENEBILIRLIK.md`) ve test kapsamı (`docs/TEST_KAPSAMI.md`). v5.3.1 kalite kontrol bulgularını
giderir (bağlantı dönüşünde sayfa yenileme, küçük ekranda konsol düğmeleri, harita veri bloklarının çakışması).
v5.4 ile harita **gerçek trafiği** de gösterebilir: ADS-B alıcısı (SBS-1 / aircraft.json), kayıt ve kayıttan
oynatma, STCA, acil durum kodu ve veri kesintisi uyarıları, kayıt doğrulama aracı. v5.5 ile **kurulum sihirbazı**
(`KURULUM.cmd` / `kurulum.sh`: İleri > İleri > Son) ve **fark güncellemesi** gelmiştir: güncellemede yalnızca
değişen dosyalar indirilir ve kopyalanır, değişmeyenler diskte ikinci kez yer tutmaz, istasyonlar merkezi
sunucudan kendiliğinden güncellenebilir; Windows için tek dosyalık **kurulum programı**
(`GOKVATAN-Kurulum-<sürüm>.exe`, Python içinde) eklenmiştir. Sürümler arası değişiklikler için
`CHANGELOG.md`, projenin genel özeti için `PROJE_OZETI.md` dosyasına bakın.

> **Not:** Eğitim ve karar destek amaçlıdır. Gerçek operasyonda AIP Türkiye, güncel NOTAM, onaylı uçuş planlama
> sistemleri ve üretici dokümanları esas alınmalıdır. Nihai karar yetkili personelindir.

---

## Hangi havacılık sorununa ne çözüm getirildi?

| Gerçek sorun | v3.3'teki durum | v4.0 çözümü | Modül |
|---|---|---|---|
| **Havada çarpışma riski** | Yok | STCA + TCAS-II mantığı: CPA, *tau*, irtifaya göre TA/RA eşikleri, koordineli **TIRMAN/ALÇAL** tavsiyesi; pilot RA'ya 5 sn içinde ±1500 fpm ile uyar, "clear of conflict" sonrası seviyeye döner | `avionics/conflict.py`, `sim.py` |
| **Yakıt bitmesi (fuel exhaustion)** | Sadece kg/saat gösteriliyordu | ICAO Annex 6 yakıt planı (taksi, trip, %5 contingency, alternatif, 30/45 dk final rezerv) + uçuş içi **MINIMUM FUEL / MAYDAY FUEL** izleme | `avionics/fuel.py` |
| **Yanlış rota önerisi** | OSRM'nin *kara yolu (driving)* profili kullanılıyordu — uçağa otoyol rotası | A* havacılık rotalayıcısı: NOTAM'lardan tamponlu kaçınma, kuş koridoru cezası, seyir seviyesi rüzgarı, görüş hattı yumuşatma | `avionics/routing.py` |
| **Kısıtlı sahaya giriş** | Sadece rota köşe noktaları kontrol ediliyordu; iki nokta arasındaki bacak sahanın ortasından geçse bile fark edilmiyordu | Bacak (segment) bazlı büyük daire kontrolü, sahaların **alt/üst limiti** ve **aktiflik saatleri**, "sahaya ~N dk kaldı" erken uyarısı | `avionics/airspace.py` |
| **Acil durumda meydan seçimi** | Yok | Uçak tipine göre pist uzunluğu, yakıt, METAR kategorisi, yan rüzgar ve acil durum türüne göre puanlanan **divert** listesi, tek tıkla divert rotası | `avionics/diversion.py` |
| **Hava durumu yorumlama** | "Açık · 11 kt" sabit metni | METAR çözümleme, VFR/MVFR/IFR/LIFR, pist bazında karşı/yan rüzgar, hamle, **yoğunluk irtifası** (Erzurum, Van gibi yüksek meydanlar), oraj/buzlanma uyarıları | `avionics/weather.py` |
| **Kuş çarpması** | Sadece koridor çizgisi | İrtifa × mevsim (Mart–Mayıs, Ağustos–Ekim göçü) × günün saati × koridora yakınlık risk modeli | `avionics/birdstrike.py` |
| **Pilot yorgunluğu** | Yok | EASA ORO.FTL.205 azami görev süresi tablosu, sektör düşümü, WOCL (02–06), kümülatif limitler, asgari dinlenme | `avionics/fatigue.py` |
| **Motor arızası öngörüsü** | Yok | Motor trend izleme: EGT marjı regresyonu ile "limite kalan çevrim", titreşimde anomali tespiti, bakım önerisi | `avionics/health.py` |
| **Gerçek dışı uçuş hareketi** | Uçaklar sabit döngüyle rota noktaları arasında zıplıyor, irtifa sinüsle oynuyordu | Kinematik simülasyon: büyük daire, rüzgar üçgeni, tırmanış / seyir / alçalma (3:1 kuralı), faz bazlı yakıt; plan ile simülasyon aynı modeli kullanır | `avionics/sim.py` |
| **Yetkisiz erişim / iç tehdit** | `cockpit_ai` paketi eksikti | Sicil no + PIN (PBKDF2-SHA256, 200k iterasyon), 5 hatalı denemede kilit, rol bazlı yetki, **hash zincirli kurcalanmaya dayanıklı denetim kaydı** | `cockpit_ai/` |

Ayrıca v3.3'teki hatalar giderildi: sol paneldeki dil butonlarının tıklama alanı 30 px kayıktı,
CockpitAI butonu metrik kartlarla üst üste biniyordu, AI asistanındaki `CLOSED_ZONES` hatası, GV-217 uçuşunda
Balıkesir yerine Batman (`BAL`) kodu kullanılıyordu.

---

## Kurulum (personel bilgisayarı veya sunucu)

**Windows'ta `GOKVATAN-Kurulum-<sürüm>.exe`** çift tıklanır: bilinen kurulum penceresi açılır (İleri > İleri >
Kur > Bitir). Python ve gerekli tüm bileşenler dosyanın içindedir; bilgisayarda Python, internet veya komut
satırı gerekmez. Güncellemek için yeni sürümün exe'si çalıştırılır; yalnızca değişen dosyalar yazılır.

Kaynak klasörden kurmak için **Windows'ta `KURULUM.cmd`** çift tıklanır (yönetici onayı istenir),
**Linux'ta `./kurulum.sh`** çalıştırılır. Sihirbaz kurulum türünü (istasyon / merkezi sunucu), klasörü, sunucu
bağlantısını ve otomatik güncellemeyi sorar, kurulumu yapar ve programı başlatır. Bu bilgisayarda eski bir sürüm
kuruluysa aynı sihirbaz güncelleme yapar; yalnızca değişen dosyalar kopyalanır. Ayrıntılar:
`docs/ISTASYON_KURULUM.md`, `docs/SUNUCU_KURULUM.md`. Aşağıdaki bölüm geliştirme ortamı içindir.

## VS Code ile kurulum

1. **Python 3.11+** kurun (Windows'ta kurulumda *"Add python.exe to PATH"* işaretli olsun).
2. VS Code'da **File → Open Folder** ile bu klasörü açın. Sağ altta çıkan *önerilen eklentileri yükle*
   uyarısını kabul edin (Python, Pylance, Debugpy, REST Client).
3. **Terminal → Run Task… → "1) Sanal ortam oluştur ve bağımlılıkları kur"**.
4. Sol alttaki Python yorumlayıcısı olarak `.venv` seçin (Ctrl+Shift+P → *Python: Select Interpreter*).
5. **Run and Debug (Ctrl+Shift+D)** panelinden çalıştırın:
   - `GÖKVATAN Operasyon Konsolu (main.py)` — ana uygulama
   - `Personel Yönetimi (admin_app.py)` — hesap yönetimi
   - `Localhost Köprüsü (cockpit_bridge.py)` — EFB/tablet API'si
   - `Merkezi Sunucu (gokvatan_server.py)` — çok istasyonlu çalışma için ortak veri sunucusu
   - `İstasyon / Sunucu Bağlantı Ayarı` — istasyonu yerel moda veya merkezi sunucuya bağlar
   - `Konsol + Köprü birlikte`
   - `Testler (pytest)` — ya da Test Explorer (deney şişesi simgesi)

Terminalden:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python main.py
```

**Otomatik test** (`.github/workflows/test.yml`, her gönderimde GitHub Actions): Linux'ta Python 3.11 / 3.12 / 3.13
ile tüm testler (sunucu testleri PostgreSQL'de de) ve pyflakes; Windows'ta testler ve istasyon / sunucu hizmeti
kurulum betiklerinin gerçek bir Windows makinesinde kurulup kaldırılması; Linux'ta systemd ile kurulum; Windows
ve Linux kurulumlarının program özetinin aynı olduğunun denetimi; Docker imajı ve docker compose ile uçtan uca
oturum açma.

### İlk giriş
İlk çalıştırmada kayıtlı personel yoksa **İlk Kurulum — Sistem Yöneticisi** ekranı açılır; sicil no ve
6–12 haneli bir PIN belirleyin (123456, 111111 gibi zayıf PIN'ler reddedilir). Diğer personeli
**Personel ve erişim** modülünden (veya `admin_app.py` ile) sicil numarası ve rolüyle ekleyin; yöneticinin
verdiği geçici PIN ilk girişte değiştirilmeden oturum açılamaz.

Hesap dosyası `~/GOKVATAN/config/accounts.json` (Windows: `Belgeler\GOKVATAN\config\accounts.json`) içindedir;
bu dosya silinirse uygulama yeniden ilk kurulum ekranıyla açılır.

Komut satırından da hesap yönetimi yapılabilir:

```bash
python admin_app.py --list
python admin_app.py --create 1001 "Ayşe Yılmaz" captain
python admin_app.py --verify-audit
```

---

## Roller, modüller ve yetkiler

Girişten sonra personel, **sicil numarasına tanımlı rolün** izin verdiği modülleri sol gezinme çubuğunda görür.
Sistem Yöneticisi doğrudan haritaya değil **Genel bakış** sayfasına düşer ve buradan tüm modüllere geçer;
operasyon rolleri kendi ana modülleriyle açılır (kontrolör ve kaptan konsol, siber güvenlik güvenlik merkezi,
teknik ekip teknik modül, yer hizmetleri yer hizmetleri modülü, emniyet yöneticisi emniyet yönetim sistemi).
Modüller arasında Ctrl+1…9 ile geçilir.

| Modül | admin | ops | captain | atc | technical | ground | cybersecurity | safety |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Genel bakış | ● | ● | ● | ● | ● | ● | ● | ● |
| Operasyon konsolu (harita) | ● | ● | ● | ● | | | | ● |
| NOTAM | ● içe aktarma | ● içe aktarma | ● | ● | ● | | | ● |
| Emniyet merkezi | ● | ● | ● | ● | | | | ● |
| Teknik ve bakım | ● | | | | ● | | | |
| Yer hizmetleri | ● | | | | | ● | | |
| Emniyet yönetim sistemi | tümü | bildirim, kendi faaliyetleri | bildirim, kendi faaliyetleri | bildirim, kendi faaliyetleri | bildirim, kendi faaliyetleri | bildirim, kendi faaliyetleri | bildirim, kendi faaliyetleri | tümü |
| Kayıt merkezi | tümü | acil durum, operasyon, kendi görüşmeleri | kendi görüşmeleri | acil durum, kendi görüşmeleri | kendi görüşmeleri | kendi görüşmeleri | personel girişleri, asistan sorguları, denetim, kendi görüşmeleri | acil durum, operasyon, kendi görüşmeleri |
| Bildirimler | tümü + kurallar, e-posta sunucusu | kendine gelenler | kendine gelenler | kendine gelenler | kendine gelenler | kendine gelenler | kendine gelenler | kendine gelenler |
| Vardiya devri | tüm roller | kendi rolü | kendi rolü | kendi rolü | kendi rolü | kendi rolü | kendi rolü | kendi rolü |
| Güvenlik operasyon merkezi | ● | | | | | | ● | |
| Personel ve erişim | ● | | | | | | | |
| Operasyon asistanı | ● | ● | ● | ● | ● | ● | ● | ● |

Ayrıntılı izin listesi uygulamada **Rol ve yetki matrisi** sekmesindedir (`cockpit_ai/permissions.py`).
Siber güvenlik rolü güvenlik duvarı, politika, oturum ve bütünlük işlemlerini yapabilir; ancak personel hesabı
açamaz, rol / PIN atayamaz ve operasyon verisini (harita, uçuşlar, görüşme içerikleri) göremez. Rol değiştiğinde
personelin açık oturumları kapatılır; yeni yetkiler bir sonraki girişte geçerli olur.

### Açılış animasyonu
Program açılırken giriş ekranından önce Quinta Software animasyonu oynatılır; tıklama veya bir tuşla geçilir.
Sistem Yöneticisi *Dosya → Açılış animasyonu…* ile animasyonu veya sesini bu istasyon için kapatabilir;
`python main.py --animasyonsuz` tek seferlik kapatır.

### NOTAM
GÖKVATAN NOTAM yayımlamaz; AIS'in (DHMİ NOTAM ofisi) yayımladığı NOTAM'ları içe aktarır ve operasyona yansıtır.

- **İçe aktar** (Sistem Yöneticisi, Harekât): ICAO biçimindeki metni yapıştırın veya .txt dosyası seçin, *Çözümle*
  ile ön izleyin, *İçe aktar* ile kaydedin. NOTAMN / NOTAMR / NOTAMC desteklenir; aynı NOTAM iki kez aktarılmaz.
- **Gelen klasörü**: `GOKVATAN/notam_gelen` klasörüne bırakılan .txt dosyaları dakikada bir otomatik aktarılır ve
  `islenen` alt klasörüne taşınır. AIS ile kurulacak otomatik aktarım bu klasöre yazacak şekilde ayarlanır.
- **Yürürlükteki NOTAM'lar**: yer, tür ve durum filtresi; Türkçe çözümlenmiş ayrıntı, GÖKVATAN'daki etkisi ve
  özgün metin; *Haritada göster*; gerekçeyle *Elle iptal*.
- Saha NOTAM'ları haritada mor daire olarak görünür ve saha ihlali / rota önerisinde kullanılır; kapalı meydan
  ve pistler divert hesabından çıkarılır; varış meydanı kapalı olan uçuş için uyarı üretilir.
- **Uçuş brifingi**: seçili uçuşun kalkış, varış, rota koridoru ve FIR geneli NOTAM'ları; PDF bülten.

### Otomatik yazdırma
Programın ürettiği her PDF belge otomatik yazdırılır: önce **ağa bağlı yazıcı**, yoksa **USB yazıcı**. İkisi de
yoksa belge rapor klasörüne kaydedilir ve sağ altta **"Yazdırılamadı"** bildirimi çıkar (Yeniden dene, Belgeyi
aç, Klasörü aç). Yazıcılar işletim sisteminin yazıcı listesinden bulunur; sanal yazıcılar (PDF, XPS) kullanılmaz.
*Dosya → Yazıcı ayarları…* ile bulunan yazıcılar ve deneme sırası görülür; otomatik yazdırma kapatılabilir,
tercih edilen yazıcı ve kopya sayısı seçilir, deneme sayfası yazdırılır. Sonuçlar `yazdirma_kayitlari.txt`
dosyasına ve denetim kaydına yazılır.

### Emniyet yönetim sistemi (EYS / SMS)
ICAO Annex 19 ve Doc 9859'a dayalı emniyet yönetimi. Akış: **bildirim → risk değerlendirmesi → düzeltici faaliyet →
artık risk → kapanış**; her adım hash zincirli kayda eklenir, hiçbir kayıt sonradan değiştirilmez.

- **Olay bildir** (herkes): olay zamanı, yer, kategori, ilgili uçuş, başlık, açıklama, alınan ilk önlem.
  **Anonim** seçilirse kayda ad, sicil, rol ve istasyon yazılmaz; takip bildirim numarasıyla yapılır.
  Kayıt merkezindeki acil durum kaydından (TCAS RA, ayrım kaybı, yakıt) ön doldurulmuş bildirim açılabilir.
- **Bildirimlerim ve faaliyetlerim** (herkes): kendi bildirimlerinin durumu, kendisine atanan faaliyetler
  ("Tamamlandı olarak bildir…"), numarayla durum sorgusu.
- **Olay kayıtları** (Emniyet Yöneticisi): ICAO 5x5 risk matrisiyle değerlendirme (olasılık 1–5 × şiddet A–E;
  kabul edilemez / tolere edilebilir / kabul edilebilir), faaliyet atama, inceleme notu, artık risk, kapanış,
  kapsam dışı, yeniden açma, olay inceleme raporu (PDF). Kabul edilemez risk ACİL e-posta bildirimi üretir.
- **Kapanış kuralı**: açık faaliyet varken veya ilk risk kabul edilebilir değilken (tamamlanmış faaliyet ve kabul
  edilemez olmayan artık risk olmadan) olay kapatılamaz.
- **Faaliyetler**: tüm düzeltici / önleyici faaliyetler, gecikenler kırmızı; süresi geçen faaliyet için günde bir
  kez bildirim.
- **Risk ve göstergeler**: açık olay, değerlendirilmemiş olay, kabul edilemez risk, gecikmiş faaliyet, 10 gün
  hedefi, ortalama kapanış süresi; risk matrisi ısı haritası, 12 aylık bildirim grafiği, kategori dağılımı;
  3 / 6 / 12 aylık **emniyet performans raporu** (PDF).

### Kayıt merkezi
- **Personel girişleri**: başarılı / başarısız giriş, kilitlenme, çıkış, uzaktan sonlandırma, ekran kilidi;
  istasyon adı ve gerekçesiyle. Dönem, olay türü ve metin filtresi; CSV dışa aktarım.
- **Acil durum kayıtları**: acil durum bildirimleri, divert kararları, TCAS RA, ayrım kaybı, MINIMUM / MAYDAY FUEL
  ve "Acil" öncelikli görüşmeler tek listede.
- **Görüşme kayıtları**: telsiz, telefon, dahili hat, yüz yüze, e-posta, datalink görüşmeleri (kanal, yön,
  karşı taraf, uçuş, konu, özet, öncelik). Kayıtlar ayrı bir **hash zincirli** dosyada tutulur; sonradan
  değiştirilemez. Personel kendi kayıtlarını, yönetici herkesinkini görür. Konsoldan Ctrl+G ile eklenir.
- **Operasyon kaydı**, **Asistan sorguları** (gizlilik gereği yalnızca kim / ne zaman / rol) ve **Denetim kaydı**.
  Her dışa aktarım denetim kaydına yazılır.

### Bildirimler (e-posta)
Acil durum bildirimi, MINIMUM / MAYDAY FUEL, TCAS RA / ayrım kaybı, divert, kısıtlı saha ihlali, hesap
kilitlenmesi, program bütünlüğü bozulması ve istasyon ayarı değişikliğinde, kurala göre ilgili rollerdeki
personelin e-posta adresine ve tanımlı ek adreslere (ör. itfaiye, sağlık birimi) ileti gönderilir. Kurumun kendi
e-posta sunucusu kullanılır; ek ücret veya anlaşma gerekmez.

- Her bildirim programda **Bildirimler** ekranına da düşer; personel "Gördüm, onaylıyorum" ile onaylar.
  Sol menüde onay bekleyen sayısı görünür.
- ACİL bildirim süresinde (varsayılan 5 dk) onaylanmazsa üst kademeye (varsayılan Sistem Yöneticisi) iletilir.
- Aynı olay 15 dk içinde tekrar gönderilmez. Gönderim, onay ve yükseltme hash zincirli kayda yazılır.
- **Kurulum** (Sistem Yöneticisi): *Bildirimler → E-posta sunucusu* sekmesinde sunucu bilgileri girilir ve deneme
  iletisi gönderilir (Microsoft 365: `smtp.office365.com:587` STARTTLS; Google: `smtp.gmail.com:587` STARTTLS +
  uygulama parolası). *Bildirim kuralları* sekmesinde olay türü × rol seçilir. Personelin e-posta adresi
  *Personel ve erişim → E-posta adresi…* ile girilir.
- Yerel modda parola yalnızca o istasyonda saklanır. **Merkezi sunucu modunda** ayar ve parola yalnızca sunucuda
  saklanır; alıcıları belirleyen, e-postayı gönderen ve onaylanmayan bildirimi üst kademeye ileten sunucudur.
  İstasyonlar yalnızca bildirim isteği gönderir (bağlantı yoksa kuyruğa alınır). Personel e-posta adresleri
  personel yönetimi yetkisi olmayanlara maskeli gider (`a***@kurum.gov.tr`).

### Vardiya devri
Vardiyayı bırakan personel **Vardiya devri** modülünde rolünün yetkili olduğu kaynaklardan otomatik derlenen
durum özetini görür: aktif uyarılar, etkin hava sahası kısıtlamaları, vardiya içindeki acil durumlar, rötarlı /
olağan dışı uçuşlar, öncelikli ve acil görüşmeler, güvenlik bulguları (yalnızca güvenlik yetkisi olanlar).
Özet, bu rolün son devrinden (yoksa son 8 saatten) bu yana olan olayları kapsar. Devreden notunu ve devam eden
işleri yazar; **devralan personel aynı rolde olmalı ve kendi sicil no + PIN'i ile onay verir**. Devir hash
zincirli kayda yazılır (değiştirilemez), denetim kaydına `HANDOVER_SIGNED` düşer ve imza alanlı A4 **PDF tutanak**
üretilir. Personel kendi rolünün devir geçmişini, Sistem Yöneticisi tüm rollerinkini görür.

### Güvenlik operasyon merkezi
- **Durum**: denetim ve görüşme kaydı zincirleri, program bütünlüğü, güvenlik duvarı, açık oturum, başarısız
  giriş, kilitli / askıdaki hesap göstergeleri ve **tehdit bulguları** (kaba kuvvet, sicil taraması, hesap
  kilitlenmesi, yetkisiz istasyon, mesai dışı giriş, yeni istasyon, köprü erişim reddi, yetki yükseltme).
- **Oturumlar ve hesaplar**: tüm istasyonlardaki açık oturumlar; gerekçeli **uzaktan oturum sonlandırma**,
  kilit kaldırma, olay müdahalesi için **hesabı askıya alma**.
- **Köprü güvenlik duvarı**: IP izin listesi, uç nokta bazında aç / kapat, IP başına dakikalık istek sınırı,
  **acil kilit**, token yenileme (parmak iziyle), reddedilen istekler. Çalışan servis değişikliği hemen uygular.
- **Erişim politikası**: hatalı deneme sınırı, kilit süresi, PIN geçerlilik süresi, işlem yapılmadığında ekran
  kilidi, azami oturum süresi, mesai dışı saatler, oturum açılabilecek istasyonlar.
- **Program bütünlüğü**: program dosyalarının SHA-256 taban çizgisi; değişen / eklenen / silinen dosyaların tespiti.
- **Sunucu durumu** (yalnızca merkezi sunucu modunda): sunucu sürümü ve çalışma süresi, veritabanı erişimi, kayıt
  sayıları ve zincir doğrulaması, istasyonların son görülme zamanı ve açık oturumları, son yedek, istemci denetimi
  kipi, son 24 saatin hatalı giriş / hız sınırı olayları, **şu an engelli kaynaklar**, TLS ve üst kademeye iletme
  döngüsünün durumu; dikkat isteyen durumlar için uyarılar.
- Tüm değişiklikler eski → yeni değerleriyle denetim kaydına yazılır.

### Dört göz ilkesi
*Güvenlik operasyon merkezi → Erişim politikası → Kritik işlemler* bölümünden açılır. Açıkken **rol değişikliği**,
**hesap silme** ve **erişim politikası değişikliği**, aynı yetkiye sahip ikinci bir personelin sicil numarası ve
PIN'i ile onaylanmadan yapılamaz. Onaylayan kişi işlemi yapandan farklı olmalıdır; onaylayan denetim kaydına
(`approved_by`) yazılır, hatalı onay PIN'i normal giriş gibi sayılır ve hesabı kilitleyebilir. İlkeyi açmak için
politika yetkisine sahip en az iki aktif personel gerekir (aksi halde politika bir daha değiştirilemezdi);
ilkeyi kapatmak da onay ister. Merkezi sunucu modunda kural sunucuda uygulanır.

### Oturum güvenliği
Her oturum istasyon adıyla kaydedilir ve 15 sn'de bir doğrulanır; uzaktan sonlandırılan veya süresi dolan oturum
kapanır. Belirlenen süre işlem yapılmazsa ekran kilitlenir (Ctrl+L ile elle de kilitlenir); kilitliyken menü ve
pencereler gizlenir, operasyon ve uyarı izleme arka planda sürer, kilit PIN ile açılır. Genel bakış sayfası
personelin önceki giriş zamanını, istasyonunu ve arada yapılan başarısız denemeleri gösterir.

## Merkezi sunucu (çok istasyonlu çalışma)

Varsayılan **yerel modda** her bilgisayar kendi verisini tutar. Birden fazla operasyon konsolu (kule, harekât,
yer hizmetleri, güvenlik birimi) aynı personel hesaplarını, açık oturumları, güvenlik politikasını ve kayıtları
paylaşacaksa havalimanı iç ağında bir bilgisayarda **merkezi sunucu** çalıştırılır. Kurulum, PostgreSQL, HTTPS,
yedekleme ve yetki kurallarının ayrıntısı: **`docs/SUNUCU_KURULUM.md`**.

```bash
pip install -r requirements-server.txt                 # FastAPI, Uvicorn, SQLAlchemy, psycopg
export GOKVATAN_DB_URL='postgresql://gokvatan:<parola>@db-sunucu:5432/gokvatan'   # verilmezse SQLite
python gokvatan_server.py --add-station OPS-01         # istasyon anahtarı üretir (yalnızca bir kez gösterilir)
python gokvatan_server.py --create-admin 1001 --name "Ad Soyad"   # ilk sistem yöneticisi (PIN sorulur)
python gokvatan_server.py --host 0.0.0.0 --port 8790 --cert sunucu.crt --key sunucu.key
python gokvatan_server.py --list-stations | --remove-station OPS-01 | --verify | --import-local
python gokvatan_server.py --import-v4 eski/gokvatan.db   # 4.x sunucusundan geçiş (anahtarlar ve PIN'ler korunur)
python gokvatan_server.py --backup yedek.zip | --check-backup yedek.zip | --restore yedek.zip
```

Docker ile (sunucu + PostgreSQL): `cp .env.example .env` (parolayı değiştirin), `docker compose up -d --build`;
ayrıntı *Docker ile kurulum* bölümünde. Hizmet olarak: `deploy/linux/install-server.sh` (systemd) veya
`deploy/windows/install-server.ps1` (Windows hizmeti). İstasyonlar: `deploy/linux/install-client.sh`,
`deploy/windows/install-client.ps1` — **`docs/ISTASYON_KURULUM.md`**.

Her istasyonda **Dosya → İstasyon ve sunucu bağlantısı…** (Sistem Yöneticisi veya güvenlik yetkisi) ya da
oturum açmadan `python main.py --istasyon` ile sunucu adresi, istasyon anahtarı ve gerekirse kök sertifika
girilir; *Bağlantıyı sına* ile anahtar doğrulanır, uygulama yeniden başlatılır.

- **Güvenlik kararları sunucuda**: PIN doğrulama, hatalı deneme / kilitleme, oturum açma ve sonlandırma, yetki
  kontrolü ve kaydın kimin adına yazıldığı sunucuda belirlenir. İstemciye PIN özeti gönderilmez. İstasyon anahtarı
  ele geçirilse bile yönetici hesabı oluşturulamaz, başkası adına kayıt yazılamaz.
- **İki katmanlı kimlik**: istasyon anahtarı bilgisayarı, girişte verilen jeton personeli tanıtır. Jeton o istasyona
  ve oturuma bağlıdır; oturum sonlandırılınca, hesap askıya alınınca anında geçersiz olur. Rol değişikliği yeniden
  giriş gerektirmeden uygulanır.
- **Kayıtlar** (denetim, görüşme, operasyon, vardiya devri, EYS, NOTAM, bildirim) sunucuda tutulur; hash zincirini ve
  doğrulamasını sunucu yapar, her kayda doğrulanmış personeli (`by`) ve istasyonu ekler. Yetkisi olmayan personel
  denetim ve görüşme kayıtlarında yalnızca kendi kayıtlarını görür. Anonim emniyet bildirimi anonim kalır.
- **Bağlantı kesilirse** uygulama donmaz: yeni kayıtlar istasyonda kuyruğa alınır ve bağlantı gelince
  `offline` işaretiyle gönderilir. Çevrimdışı giriş yalnızca **bu istasyonda** son 12 saatte (politikadan
  ayarlanır, 0 = kapalı) çevrimiçi giriş yapmış personel için mümkündür. Hesap ve politika değişiklikleri bağlantı
  gelene kadar yapılamaz. Üst şeritte bağlantı ve oturum durumu gösterilir.
- **Giriş hız sınırı**: istasyon, ağ adresi ve istasyon anahtarı başına hatalı deneme sınırı (HTTP 429).
- **Yedekleme**: sunucu çalışırken tutarlı ve doğrulanabilir yedek; boş veritabanına geri yükleme; SQLite'tan
  PostgreSQL'e geçiş aynı yoldan.
- **İstemci denetimi**: en düşük program sürümü, program özeti ve kurcalama işaretleri girişte sunucuya
  bildirilir; sunucu eski veya onaysız programı reddedebilir. Çekirdek sürücüsü kullanılmaz; istasyon
  bilgisayarlarının sıkılaştırması için `docs/ISTEMCI_KORUMASI.md`.

## Operasyon konsolu

Arayüz, havalimanı ve hava trafik operasyon konsollarının düzenine göre tasarlanmıştır:

- **Üst şerit**: açık modül, UTC (Z) ve yerel saat, sunucu bağlantı durumu, oturumdaki personel, Kilitle / Oturumu kapat.
- **Menü çubuğu** (Dosya · Modüller · Görünüm · Operasyon · Yardım) ve klavye kısayolları
  (Ctrl+1…9 modüller, Ctrl+L kilit, Ctrl+G görüşme kaydı, Ctrl+N yeni plan, Ctrl+E düzenle, Ctrl+R rapor,
  F2 asistan, F3 emniyet araçları, F4 operasyon kaydı, Home bölgeyi sığdır).
- **Araç çubuğu**: kategori filtresi (Tümü / Yolcu / Kargo / Askeri / Genel havacılık) ve hızlı işlemler.
- **Trafik listesi**: uçuş, ICAO tip kodu, rota, FL, yer sürati ve faz; uyarılı izler renkli satırla öne çıkar.
- **Seçili uçuş paneli**: seviye (gerçek → planlanan), yer sürati / dikey hız, kalan mesafe / ETA, FOB, yakıt,
  trafik ve hava sahası durumu; plan düzenleme, operasyon kaydı, rapor ve acil durum / divert işlemleri.
- **Harita (scope)**: çevrimdışı vektör harita (Natural Earth; internet gerekmez), enlem/boylam ızgarası,
  gerçek yönünde pistler, ICAO kodları, kısıtlı sahalar (SFC–FL250 gibi dikey limitlerle), kuş göç koridorları.
  İzler kare sembol + 2 dk hız vektörü + iz geçmişi ile, **veri blokları** üç satır (uçuş no / FL ve trend + GS /
  varış ve tip) olarak çizilir; bloklar çakışmayacak şekilde yerleştirilir. TA/RA, yakıt ve saha uyarıları
  veri bloğunun üstünde etiketlenir. Tekerlek ile yakınlaştırma, sürükleyerek kaydırma, sağ tık ile işlem menüsü.
  Kurulumla gelen **SIM-01 / SIM-02** uçuşları aynı seviyede karşılıklı uçan bir TCAS eğitim senaryosudur.
- **Aktif uyarılar** ve **operasyon kaydı** sekmeleri; yeni uyarıda kısa uyarı tonu (Görünüm menüsünden kapatılabilir).
- **Durum çubuğu**: trafik kaynağı (simülasyon, alıcı veya kayıt; iz sayısı ve son verinin yaşı, veri kesilince kırmızı), METAR ve yüksek irtifa rüzgarı veri durumu, aktif saha sayısı, imleç koordinatı, menzil.
- **Emniyet merkezi**: yakıt planı · METAR ve pist rüzgarı · acil durum / divert · trafik (STCA/TCAS) · kuş riski ·
  ekip FTL · motor durum izleme (bakım yetkisiyle).
- **PDF rapor**: belge numaralı, her sayfada başlık/altbilgi ve sayfa numarası olan, siyah-beyaz yazıcıya uygun
  Türkçe uçuş operasyon raporu (simülasyondan yakıt ve faz verileriyle, imza bölümüyle).
- **Operasyon asistanı** örnek komutlar: `metar LTFM`, `yakıt A320 ESB IST karşı rüzgar 30`, `acil TK-1846 motor arızası`,
  `tcas`, `ftl 06:30 4 sektör 11 saat`, `motor TC-JRA`, `mel`, `rötar tazminatı`, `denetim`. Sayısal sonuçlar
  `avionics` ile deterministik hesaplanır; yerelde Ollama kuruluysa serbest sorular ona sorulur.

### Uçuş tarifesi

*Dosya → Tarife kaynağı* (yönetici / siber güvenlik) ile havalimanının tarifesi bir CSV / JSON dosyasından veya HTTP(S)
servisinden otomatik alınır; örnek uçuşların yerine geçer. Geliş / gidiş, kapı, park, rötar ve iptaller **Uçuş tarifesi**
modülündedir. Kaynak kesilirse son tarife korunur ve uyarı verilir. Gözetim verisi yokken haritadaki konumlar tarife
saatlerinden hesaplanan tahmindir. Kurulum ve dosya biçimi: `docs/ISTASYON_KURULUM.md` → "Uçuş tarifesi".

### Gerçek trafik (ADS-B)

Varsayılan kaynak dahili simülasyondur. *Dosya → Trafik kaynağı* (yönetici / siber güvenlik) ile kurum ağındaki
bir ADS-B alıcısına (dump1090 / readsb: SBS-1 TCP 30003 veya aircraft.json) bağlanılır ya da bir kayıt oynatılır.

- Çağrı işareti bir uçuş planıyla eşleşen iz plan kimliğiyle; eşleşmeyen iz ICAO adresi veya çağrı işaretiyle ve
  veri bloğunda SSR koduyla (`A3341`) gösterilir. 12 sn güncellenmeyen iz `CST` (son konum) olarak soluklaşır.
- Uyarılar: STCA ön uyarı / uyarı ve ayrım kaybı, saha ihlali, NOTAM, **ACİL DURUM** (7500 / 7600 / 7700) ve
  **GÖZETİM VERİSİ YOK**.
- Kayıt doğrulama: `python -m gokvatan.surveillance_check kayit.log --md rapor.md --csv uyarilar.csv`.
- Alıcısız deneme: `python -m gokvatan.traffic --ornek-kayit ornek.log` (sentetik kayıt).

Kurulum: `docs/ISTASYON_KURULUM.md` → "Gerçek trafik: ADS-B alıcısı". ADS-B kimlik doğrulamasızdır; gözetim
görüntüsü karar desteğidir, kurumun onaylı gözetim sisteminin yerine geçmez.

## Localhost köprüsü (EFB / tablet entegrasyonu)

`python cockpit_bridge.py` yalnızca `127.0.0.1:8765` adresinde dinler. `/api/health` dışındaki uç noktalar
`X-Bridge-Token` başlığı ister (`python cockpit_bridge.py --show-token`). Tüm istekler Güvenlik operasyon
merkezinden yönetilen güvenlik duvarından geçer (IP izin listesi, uç nokta kontrolü, istek sınırı, acil kilit). Konsol açıkken canlı durum 2 sn'de
bir paylaşılır. Örnek istekler için `bridge.http` dosyasını VS Code REST Client ile açın.

| Uç nokta | Açıklama |
|---|---|
| `GET /api/health` | Servis ve radar durumu |
| `GET /api/flights` | Canlı uçuşlar (faz, GS, FOB, ETA, yakıt durumu) |
| `GET /api/advisories` | TCAS/STCA tavsiyeleri |
| `GET /api/airports` | Meydan veritabanı |
| `GET /api/metar?raw=…` / `?icao=LTFM` | METAR çözümleme + pist rüzgarı |
| `POST /api/fuel-plan` | ICAO yakıt planı |
| `POST /api/diversion` | Acil durum meydan sıralaması |
| `POST /api/route` | A* havacılık rotası |
| `POST /api/ftl` | EASA FTL kontrolü |

## Proje yapısı

```
main.py              Giriş noktası (--istasyon: bağlantı ayarı)
gokvatan_server.py   Merkezi sunucu giriş noktası
gokvatan/            Uygulama paketi
  config.py          Dizinler, kategoriler, kısıtlı sahalar, başlangıç verileri
  models.py          Model / Flight / DataMgr / OperationLog
  ops.py             Simülasyon / canlı iz + trafik / yakıt / saha izleme ve uyarılar (arayüzsüz, test edilebilir)
  traffic.py         Trafik kaynağı: ADS-B alıcısı (SBS-1, aircraft.json), kayıt, kayıttan oynatma
  surveillance_check.py  Gözetim kaydı doğrulama raporu (QC K-1)
  reporting.py       PDF uçuş operasyon raporu ve yazdırma
  passenger.py       SHY-YOLCU yolcu hakları hesaplayıcısı
  handover.py        Vardiya devir teslimi: durum özeti, PIN onayı, PDF tutanak
  sms.py             Emniyet Yönetim Sistemi: bildirim, risk matrisi, faaliyet, göstergeler, PDF raporlar
  notam.py           NOTAM çözümleme / içe aktarma, haritaya ve divert hesabına yansıma, uçuş brifingi
  printing.py        Otomatik yazdırma: yazıcı bulma, ağ → USB sırası, yazdırma kaydı
  intro.py           Açılış animasyonu ayarı, kare çözme, ses
  marka.py           GÖKVATAN logosu ve simgesi (ekran, PDF başlığı); kaynak SVG'ler docs/marka/
  assets/            GÖKVATAN logosu ve simgesi, açılış animasyonu (intro.webp, intro.wav), Quinta Software logosu
  mapdata.py         Çevrimdışı vektör harita (data/basemap.json)
  ui/                theme, mainwindow (kabuk + konsol), overview (genel bakış), scope (harita),
                     records (kayıt merkezi), security (güvenlik merkezi), handover (vardiya devri),
                     station (istasyon / sunucu bağlantısı), notifications (bildirimler), sms (emniyet
                     yönetim sistemi), notam, printing (bildirim kutusu, yazıcı ayarları), dialogs, safety,
                     trafficsrc (trafik kaynağı)
admin_app.py         Personel yönetimi giriş noktası
cockpit_bridge.py    Localhost köprüsü giriş noktası
avionics/            Arayüzden bağımsız havacılık hesap çekirdeği (yalnızca standart kütüphane; adsb: ADS-B ayrıştırma)
cockpit_ai/          Veri deposu (store: yerel / merkezi sunucu, çevrimdışı kuyruk),
                     merkezi sunucu (server/: db = veritabanı katmanı, app = FastAPI uçları,
                     rules = yetki kuralları, cli = komut satırı),
                     e-posta olay bildirimi (notify),
                     erişim, roller (permissions), hesaplar, güvenlik politikası (policy), oturumlar (sessions),
                     görüşme kaydı (comms), köprü + güvenlik duvarı (bridge, firewall), bütünlük (integrity),
                     tehdit analizi (threats), denetim kaydı, CockpitAI, yönetim paneli
tests/               pytest birim + entegrasyon testleri (sunucu testleri GOKVATAN_TEST_PG ile PostgreSQL'de de);
                     test_gui.py arayüz duman testleri (GOKVATAN_GUI_TESTS=1, ekran, ayrı süreçte)
deploy/              linux/ (systemd, kurulum betikleri), windows/ (istasyon ve hizmet kurulumu)
docs/                SUNUCU_KURULUM.md (sunucu kurulumu), ISTASYON_KURULUM.md, ISTEMCI_KORUMASI.md (sıkılaştırma),
                     YOL_HARITASI.md (geliştirme yol haritası); MIMARI.md, TEHDIT_MODELI.md,
                     IZLENEBILIRLIK.md, TEST_KAPSAMI.md (sertifikasyona hazırlık)
.vscode/             Çalıştır/hata ayıkla, görevler, test ve eklenti ayarları
bridge.http          Köprü API'si için hazır istekler
```

Veriler (yerel modda): hesaplar, denetim kaydı ve canlı durum `~/GOKVATAN` (Windows: `Belgeler\GOKVATAN`) altında,
uçuş/model/firma ayarları ve PDF raporlar uygulama klasöründe (yazılamıyorsa kullanıcı klasöründe) tutulur.
`GOKVATAN_HOME` ortam değişkeniyle tüm veri klasörü değiştirilebilir.

> Not: Daha önce v3.3 çalıştırdıysanız eski `config/flights.json` kullanılmaya devam eder. Yeni TCAS eğitim
> senaryosunu görmek için bu dosyayı silin veya yedekleyin; uygulama varsayılan uçuşları yeniden oluşturur.

## Veri kaynakları

Natural Earth 1:10m (vektör harita, kamu malı, çevrimdışı) · airportsdata (dünya meydanları, MIT) · Open-Meteo (yüksek irtifa rüzgarı, anahtarsız) · aviationweather.gov
(METAR, anahtarsız). İnternet yoksa uygulama bu verileri atlayarak çalışmaya devam eder. Gerçek trafik: kurum ağındaki
ADS-B alıcısı (isteğe bağlı, internet gerekmez).

## Ekip

Yazılım Ekibi Lideri: Yiğit MERTOĞLU · Reklamlama ve Sunum: Mete KARACA · Proje Koordinatörü: Ayşen Mercan DUYAR ·
Yazılım Ekibi: Yiğit MERTOĞLU, Rüzgar ŞENTABAKLAR, Hüseyin AKKOÇ
