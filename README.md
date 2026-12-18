# GÖKVATAN v4.0 — Uçuş Operasyon ve Emniyet Karar Destek Sistemi

GÖKVATAN, Türkiye hava sahasındaki askerî, kargo, yolcu ve sivil uçuşları canlı radar üzerinde izleyen,
rota ve yakıt planlayan ve uçuş emniyeti için karar desteği veren bir masaüstü uygulamasıdır.
v4.0 ile v3.3'ün görsel radarı korunmuş, altına test edilmiş bir **havacılık hesap çekirdeği (`avionics/`)**
ve **güvenli erişim / yapay zekâ katmanı (`cockpit_ai/`)** eklenmiştir.

> ⚠️ Eğitim ve karar destek amaçlıdır. Gerçek operasyonda AIP Türkiye, güncel NOTAM, onaylı uçuş planlama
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

## VS Code ile kurulum

1. **Python 3.11+** kurun (Windows'ta kurulumda *"Add python.exe to PATH"* işaretli olsun).
2. VS Code'da **File → Open Folder** ile bu klasörü açın. Sağ altta çıkan *önerilen eklentileri yükle*
   uyarısını kabul edin (Python, Pylance, Debugpy, REST Client).
3. **Terminal → Run Task… → "1) Sanal ortam oluştur ve bağımlılıkları kur"**.
4. Sol alttaki Python yorumlayıcısı olarak `.venv` seçin (Ctrl+Shift+P → *Python: Select Interpreter*).
5. **Run and Debug (Ctrl+Shift+D)** panelinden çalıştırın:
   - `▶ GÖKVATAN Radar (main.py)` — ana uygulama
   - `👤 Personel Yönetimi (admin_app.py)` — hesap yönetimi
   - `🔌 Localhost Köprüsü (cockpit_bridge.py)` — EFB/tablet API'si
   - `🚀 Radar + Köprü birlikte`
   - `🧪 Testler (pytest)` — ya da Test Explorer (deney şişesi simgesi)

Terminalden:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python main.py
```

### İlk giriş
İlk çalıştırmada kayıtlı personel yoksa **İlk Kurulum — Sistem Yöneticisi** ekranı açılır; sicil no ve
6–12 haneli bir PIN belirleyin (123456, 111111 gibi zayıf PIN'ler reddedilir). Diğer personeli
`admin_app.py` ile ekleyin; yöneticinin verdiği geçici PIN ilk girişte değiştirilir.

Komut satırından da hesap yönetimi yapılabilir:

```bash
python admin_app.py --list
python admin_app.py --create 1001 "Ayşe Yılmaz" captain
python admin_app.py --verify-audit
```

---

## Roller ve yetkiler

| Rol | Radar | Uçuş yönetimi | Emniyet Merkezi | Bakım | Yer hizm. | Denetim | Hesaplar |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| `admin` Sistem Yöneticisi | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `ops` Uçuş Harekât Uzmanı | ✔ | ✔ | ✔ | | | | |
| `captain` Kaptan Pilot | ✔ | | ✔ | | | | |
| `atc` Hava Trafik Kontrolörü | ✔ | | ✔ | | | | |
| `technical` Teknik Ekip | | | | ✔ | | | |
| `ground` Yer Hizmetleri | | | | | ✔ | | |
| `cybersecurity` Siber Güvenlik | | | | | | ✔ | |

Tüm roller CockpitAI'yi kullanabilir; asistan yalnızca rolün yetkili olduğu verileri gösterir.

---

## Uygulama içinde

- **Radar**: uçak etiketlerinde FL, tırmanış/alçalma oku, yer hızı, faz. TA (turuncu), RA (kırmızı) ve
  yakıt uyarısı halkaları; uçaklar arasında CPA süresi ve dikey ayrımı gösteren çatışma çizgileri.
  Kurulumla gelen **SIM-01 / SIM-02** uçuşları aynı seviyede (FL330) karşılıklı uçan bir TCAS eğitim senaryosudur.
- **Uçuş popup'ı**: faz, GS, dikey hız, kalan mesafe, ETA, FOB, yakıt durumu, trafik durumu ve **ACİL** butonu.
- **🛡 Emniyet Merkezi**: Yakıt Planı · METAR & Pist · Acil Divert · Trafik TCAS/STCA · Kuş Riski · Ekip FTL · Motor Sağlığı.
- **CockpitAI** örnek komutlar: `metar LTFM`, ham METAR yapıştırma, `yakıt A320 ESB IST karşı rüzgar 30`,
  `yakıt TK-1846`, `acil TK-1846 motor arızası`, `tcas`, `ftl 06:30 4 sektör 11 saat`, `motor TC-JRA`,
  `mel`, `rötar tazminatı`, `denetim`. Sayısal sonuçlar her zaman deterministik olarak `avionics` ile
  hesaplanır; yerelde **Ollama** kuruluysa serbest sorular ona (veri makineden çıkmadan) sorulur.
- **Yeni uçuş**: kayıtta servis tavanı, menzil ve kısıtlı saha ihlali kontrol edilir.

## Localhost köprüsü (EFB / tablet entegrasyonu)

`python cockpit_bridge.py` yalnızca `127.0.0.1:8765` adresinde dinler. `/api/health` dışındaki uç noktalar
`X-Bridge-Token` başlığı ister (`python cockpit_bridge.py --show-token`). Radar açıkken canlı durum 2 sn'de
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
main.py              Radar arayüzü (Tkinter) — v3.3 üzerine v4.0 entegrasyonu
admin_app.py         Personel yönetimi giriş noktası
cockpit_bridge.py    Localhost köprüsü giriş noktası
avionics/            Arayüzden bağımsız havacılık hesap çekirdeği (yalnızca standart kütüphane)
cockpit_ai/          Erişim, roller, denetim kaydı, CockpitAI, köprü, yönetim paneli
tests/               pytest birim + entegrasyon testleri
.vscode/             Çalıştır/hata ayıkla, görevler, test ve eklenti ayarları
bridge.http          Köprü API'si için hazır istekler
```

Veriler: hesaplar, denetim kaydı ve canlı durum `~/GOKVATAN` (Windows: `Belgeler\GOKVATAN`) altında,
uçuş/model/firma ayarları ve PDF raporlar uygulama klasöründe (yazılamıyorsa kullanıcı klasöründe) tutulur.
`GOKVATAN_HOME` ortam değişkeniyle tüm veri klasörü değiştirilebilir.

> Not: Daha önce v3.3 çalıştırdıysanız eski `config/flights.json` kullanılmaya devam eder. Yeni TCAS eğitim
> senaryosunu görmek için bu dosyayı silin veya yedekleyin; uygulama varsayılan uçuşları yeniden oluşturur.

## Veri kaynakları

OpenStreetMap (harita karoları) · Open-Meteo (yüksek irtifa rüzgarı, anahtarsız) · aviationweather.gov
(METAR, anahtarsız). İnternet yoksa uygulama bu verileri atlayarak çalışmaya devam eder.

## Ekip

Yazılım Ekibi Lideri: Yiğit MERTOĞLU · Reklamlama ve Sunum: Mete KARACA · Proje Koordinatörü: Ayşen Mercan DUYAR ·
Yazılım Ekibi: Yiğit MERTOĞLU, Rüzgar ŞENTABAKLAR, Hüseyin AKKOÇ
