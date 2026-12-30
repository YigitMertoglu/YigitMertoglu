# GÖKVATAN — Test kapsamı raporu

Sürüm 5.5 itibarıyla geçerlidir. Son elle ölçüm: 28.12.2026 (5.5); güncel değerler her gönderimde otomatik testin
özetinde ve `test-kapsami` iş çıktısındadır. Bu rapor, testlerin kodun ne kadarını
çalıştırdığını ve çalıştırmadığı yerlerin neden kapsam dışı kaldığını gösterir. Gereksinimlerin testlere
izlenmesi `docs/IZLENEBILIRLIK.md`, tehditler ve karşı önlemler `docs/TEHDIT_MODELI.md` dosyasındadır.

## 1. Yöntem

- Araç: `coverage.py`, **satır ve dal** kapsamı (`pyproject.toml` → `[tool.coverage.*]`). *Toplam* sütunu
  coverage.py'nin birleşik ölçüsüdür: (çalışan satır + çalışan dal) / (satır + dal).
- Kapsam: `avionics`, `cockpit_ai`, `gokvatan` paketleri. Testler ve betikler ölçüme girmez.
- Çalıştırılan testler: tüm pytest testleri; sunucu testleri hem SQLite hem PostgreSQL 16 ile; arayüz duman
  testleri sanal ekranda (`xvfb-run`, `GOKVATAN_GUI_TESTS=1`) ve kendi süreçlerinde. İki çalıştırmanın kapsamı
  birleştirilir (`coverage run --append`).
- Otomatik test: her gönderimde Linux / Python 3.12 işinde ölçülür. Rapor işin özetine yazılır ve `test-kapsami`
  adlı iş çıktısında (Markdown, JSON, HTML) saklanır.
- **Alt sınırlar** (otomatik testte; altına düşülürse iş başarısız olur): havacılık hesapları %85, merkezi sunucu
  %85, erişim ve kayıt çekirdeği %80, uygulama çekirdeği %80, arayüz %50. Sınırlar ölçülen değerin birkaç puan
  altındadır: amaç kapsamın fark edilmeden düşmesini önlemektir.
- Gruplama `.github/scripts/kapsam_raporu.py` dosyasındadır. *Arayüz ve etkileşimli araçlar*: `gokvatan/ui/`,
  `cockpit_ai/ui.py`, `cockpit_ai/admin_gui.py`, `cockpit_ai/admin.py` (etkileşimli komut satırı),
  `gokvatan/sound.py`, `gokvatan/kurulum/sihirbaz.py` (kurulum sihirbazı, %81).

## 2. Sonuç

| Grup | Dosya | Satır | Satır kapsamı | Dal | Dal kapsamı | Toplam |
|---|---:|---:|---:|---:|---:|---:|
| Havacılık hesapları (`avionics`) | 14 | 1647 | %94 | 546 | %87 | **%93** |
| Merkezi sunucu (`cockpit_ai/server`) | 10 | 1702 | %89 | 474 | %78 | **%87** |
| Erişim ve kayıt çekirdeği (`cockpit_ai`) | 16 | 2632 | %87 | 796 | %77 | **%85** |
| Uygulama çekirdeği (`gokvatan`) | 18 | 3754 | %88 | 1098 | %78 | **%86** |
| Arayüz ve etkileşimli araçlar (Tkinter) | 22 | 7918 | %69 | 1970 | %49 | **%65** |
| Arayüz dışındaki tüm kod | 58 | 9735 | %89 | 2914 | %79 | **%87** |

Tüm kod (arayüz dahil): **%77**.

### Modüller (arayüz dışı, en düşükten)

| Modül | Satır | Dal | Toplam |
|---|---:|---:|---:|
| `cockpit_ai/__init__.py` | 12 | 4 | %31 |
| `gokvatan/intro.py` | 110 | 22 | %53 |
| `cockpit_ai/engine.py` | 263 | 108 | %65 |
| `cockpit_ai/server/cli.py` | 188 | 58 | %72 |
| `gokvatan/config.py` | 62 | 12 | %73 |
| `cockpit_ai/paths.py` | 110 | 14 | %73 |
| `cockpit_ai/server/__init__.py` | 44 | 2 | %74 |
| `gokvatan/models.py` | 179 | 42 | %78 |
| `cockpit_ai/comms.py` | 43 | 16 | %80 |
| `gokvatan/printing.py` | 182 | 54 | %80 |
| `gokvatan/reporting.py` | 165 | 32 | %80 |
| `cockpit_ai/sessions.py` | 159 | 44 | %81 |
| `gokvatan/kurulum/__main__.py` | 125 | 32 | %82 |
| `cockpit_ai/threats.py` | 120 | 72 | %82 |
| `gokvatan/kurulum/kaynak.py` | 88 | 16 | %83 |
| `cockpit_ai/server/limits.py` | 101 | 28 | %83 |
| `avionics/weather.py` | 189 | 88 | %84 |
| `cockpit_ai/notify.py` | 376 | 130 | %84 |
| `gokvatan/ops.py` | 388 | 140 | %84 |
| `cockpit_ai/server/rules.py` | 39 | 12 | %84 |
| `gokvatan/traffic.py` | 404 | 108 | %85 |
| `cockpit_ai/bridge.py` | 203 | 48 | %86 |
| `cockpit_ai/policy.py` | 133 | 40 | %86 |
| `gokvatan/kurulum/motor.py` | 542 | 184 | %88 |
| `cockpit_ai/server/db.py` | 316 | 82 | %88 |
| `avionics/geo.py` | 109 | 28 | %89 |
| `gokvatan/mapdata.py` | 19 | 0 | %89 |
| `cockpit_ai/firewall.py` | 113 | 30 | %90 |
| `cockpit_ai/accounts.py` | 464 | 138 | %90 |
| `gokvatan/notam.py` | 507 | 172 | %90 |
| `cockpit_ai/server/status.py` | 108 | 30 | %90 |
| `gokvatan/sms.py` | 525 | 168 | %90 |
| `cockpit_ai/server/app.py` | 654 | 180 | %90 |
| `cockpit_ai/client_guard.py` | 87 | 30 | %91 |
| `avionics/airspace.py` | 74 | 24 | %91 |
| `cockpit_ai/server/backup.py` | 121 | 44 | %91 |
| `cockpit_ai/server/clientcheck.py` | 70 | 18 | %91 |
| `avionics/fatigue.py` | 97 | 30 | %91 |
| `cockpit_ai/server/updates.py` | 61 | 20 | %91 |
| `avionics/health.py` | 95 | 34 | %91 |
| `gokvatan/handover.py` | 195 | 44 | %92 |
| `avionics/conflict.py` | 103 | 36 | %93 |
| `cockpit_ai/store.py` | 405 | 86 | %93 |
| `cockpit_ai/audit.py` | 47 | 10 | %93 |
| `avionics/fuel.py` | 153 | 34 | %93 |
| `avionics/adsb.py` | 288 | 96 | %94 |
| `avionics/sim.py` | 159 | 36 | %95 |
| `gokvatan/surveillance_check.py` | 214 | 54 | %95 |
| `gokvatan/passenger.py` | 48 | 18 | %95 |
| `avionics/routing.py` | 173 | 60 | %96 |
| `avionics/birdstrike.py` | 79 | 40 | %97 |
| `avionics/diversion.py` | 68 | 22 | %97 |
| `avionics/airports.py` | 60 | 18 | %97 |
| `cockpit_ai/integrity.py` | 71 | 22 | %100 |
| `cockpit_ai/permissions.py` | 26 | 4 | %100 |
| `gokvatan/__init__.py` | 1 | 0 | %100 |

## 3. Kapsanmayan yollar ve gerekçeleri

Arayüz dışındaki modüllerde %80'in altında kalanlar ve güvenlik açısından önemli eksikler tek tek incelendi.

| Modül | Kapsanmayan | Gerekçe / nasıl doğrulanıyor |
|---|---|---|
| `cockpit_ai/engine.py` | Yerel dil modeli (Ollama) yolu, serbest metin yanıtları | İsteğe bağlı, yerel model gerektirir. Hesap yapan deterministik yollar (METAR, yakıt, divert, FTL, MEL, yetki) testli (`AV-03`, `AV-06`–`AV-08`, `OP-11`). |
| `gokvatan/intro.py` | Ses çalma, video kare zamanlaması | Ses aygıtı ve gerçek zaman gerektirir; ayarlar, kare çözme ve en-boy oranı testli (`OP-10`). |
| `cockpit_ai/server/cli.py` | Sunucunun başlatılması (`run`, Uvicorn), etkileşimli PIN girişi | Gerçek makinelerde, her gönderimde kurulum denetimlerinde çalışır (Windows hizmeti, Linux systemd, Docker; `KUR-03`–`KUR-05`) ama bu işler kapsam ölçümüne girmez. Diğer komutlar testli (`KUR-07`). |
| `cockpit_ai/paths.py` | Windows'a özgü klasör yolları | Ölçüm Linux'ta yapılır; Windows yolları Windows işinde testlerle ve kurulum denetimiyle çalışır (ölçülmez). |
| `gokvatan/config.py`, `gokvatan/models.py` | Eski sürüm dosyalarından geçiş, bozuk dosya dalları | Geriye dönük uyumluluk dalları; bozuk dosyada program varsayılanla açılır. |
| `gokvatan/ops.py` | Hava durumu indirme | Ağ gerektirir; testlerde kapatılır. Dış veri yokken program çalışır (`G6-2`). |
| `cockpit_ai/server/__init__.py` | Komut satırı giriş noktası | `cli.py` ile aynı (gerçek makinelerde çalışır). |
| `avionics/diversion.py`, `avionics/airports.py` | Uç durum dalları (meydan bulunamadı, yakıt sınırı kenarları) | Ana sıralama ve yakıt sınırı testli (`AV-07`). |
| `cockpit_ai/bridge.py` | Çalıştırma (`main`) ve bazı uç noktaların hata dalları | Bu çalışmada gövde sınırı, bozuk JSON, eksik alan ve rota ucu testleri eklendi (`ERS-08`). |

Arayüz (%60): duman testleri her rolde her modül sayfasını, ana pencereleri ve emniyet araçlarını açar
(`ARY-01`–`ARY-03`). Her düğmenin ve form dalının otomatik testi yoktur; görsel tasarım ve iş akışları ekran
görüntüleriyle elle denetlenir. En düşük kapsamlı arayüz modülleri:

| Modül | Satır | Toplam |
|---|---:|---:|
| `cockpit_ai/admin.py` | 104 | %0 |
| `gokvatan/ui/intro.py` | 145 | %28 |
| `cockpit_ai/admin_gui.py` | 278 | %35 |
| `gokvatan/ui/printing.py` | 191 | %35 |
| `gokvatan/sound.py` | 53 | %36 |
| `gokvatan/ui/station.py` | 150 | %43 |
| `gokvatan/ui/notam.py` | 346 | %48 |
| `cockpit_ai/ui.py` | 351 | %50 |

- `cockpit_ai/admin.py`: etkileşimli komut satırı yönetim aracı (klavyeden soru-cevap); arayüz testi yok.
- `cockpit_ai/admin_gui.py`: ayrı açılan personel yönetim paneli; duman testleri açmaz.
- `gokvatan/ui/intro.py`, `gokvatan/sound.py`: açılış animasyonu ve ses; testlerde kapalıdır (ses aygıtı yok).
- `gokvatan/ui/printing.py`, `gokvatan/ui/station.py`: pencereler açılır, ama yazıcı taraması ve istasyon
  ayarının kaydedilmesi yürütülmez (gerçek yazıcı / ağ gerektirir).
- `gokvatan/ui/notam.py`, `cockpit_ai/ui.py`: liste görünümü ve giriş penceresi testli; NOTAM içe aktarma
  adımları, PIN değiştirme ve asistan sohbet dalları duman testlerinde yürütülmez.

Bu pencerelerin arkasındaki mantık arayüzden bağımsız olarak testlidir: hesap ve yetki (`ERS-01`–`ERS-06`),
yazdırma sırası (`OP-09`), NOTAM ayrıştırma ve içe aktarma (`OP-07`, `OP-08`), açılış ayarları (`OP-10`).

## 4. Bu çalışmada eklenen testler

Kapsam incelemesinde test edilmediği görülen güvenlik yolları için:

- `tests/test_server.py::test_token_reuse_after_logout_or_account_removal`: çıkıştan sonra jetonun yeniden
  kullanılması, uydurma jeton, silinen hesabın jetonu.
- `tests/test_server.py::test_admin_unlock_reset_and_revoke_user_on_server`: sunucuda kilit açma, PIN sıfırlama
  (yetkisiz rol reddedilir), bir personelin tüm oturumlarını sonlandırma.
- `tests/test_server.py::test_spool_cannot_claim_another_actor`: çevrimdışı kuyrukta başka personel adına yazım.
- `tests/test_backup.py::test_cli_administration_commands`: sunucu komut satırı (istasyon, ilk yönetici, doğrulama,
  durum, yedek, geri yükleme).
- `tests/test_cockpit_ai.py::test_bridge_rejects_bad_input`: köprünün gövde sınırı ve hatalı istek yanıtları.
- `tests/test_gui.py` (8 test): arayüz duman testleri, otomatik testte sanal ekranda; 5.3.1 ile bağlantı dönüşünde
  sayfa yenileme, küçük ekranda konsol düğmeleri ve harita veri bloklarının çakışmaması, 5.4 ile kayıttan
  oynatılan gözetim verisi de sınanır.
- 5.4: `tests/test_adsb.py` (18 test fonksiyonu, parametreli durumlarla 23 test): ADS-B ayrıştırma, iz birleştirme,
  yerel TCP / HTTP sunucusuyla alıcı bağlantısı ve kesinti, kayıt ve oynatma, operasyon motorunun canlı izlerle
  uyarıları, kayıt doğrulama aracı. Gerçek alıcı yerine yerel sunucular ve kayıtlar kullanılır.
- 5.5: `tests/test_kurulum.py` (15 test fonksiyonu, parametreli durumlarla 26 test): sürüm dosya listesi ve güvensiz
  girdiler, fark güncellemesi ve sabit bağlantı (aynı dosya düğümü denetlenir), geri alma ve temizlik, onarım,
  eski sürüm reddi, yarıda kalan güncellemede etkin sürümün korunması, bağımlılık kurulumu, kilit ve disk alanı,
  5.4 yerleşiminden geçiş, başlatıcı, komut satırı, gerçek sunucudan (yerel uvicorn) yalnızca değişen dosyaların
  indirilmesi, sihirbazın ürettiği betik komutları ve gizli bilgilerin günlükte gizlenmesi. `tests/test_gui.py`'ye
  sihirbazın tüm sayfaları, başarılı ve başarısız kurulum, sunucu türü ve yönetici olmayan kullanıcı için iki test
  eklendi (toplam 8). Kurulum motoru %88, sunucu dağıtımı (`updates.py`) %91.
- 5.6: `tests/test_schedule.py` (23 test fonksiyonu, parametreli durumlarla 35 test) ve bir arayüz testi: tarife okuma,
  kesinti davranışı, servis anahtarı, uçuş planlarına ve haritaya yansıma.
- 5.5 kurulum programı: `tests/test_exe.py` (3 test): exe içeriğini hazırlayan araç (program dosyaları, Python
  çalışma ortamından çıkarılanlar, ortam işareti, paket indirme komutu, görsel boyutları, komut satırı) ve
  Inno Setup betiğinin içerik ve kurulum betiğiyle tutarlılığı. Araç `deploy/` altında olduğundan kapsam ölçümüne
  girmez. Exe'nin kendisi otomatik testte gerçek Windows'ta sınanır (`.github/scripts/windows-exe.ps1`):
  internetsiz sessiz kurulum, yeniden çalıştırma, sunucuya bağlama, yeni sürümle fark güncellemesi, eski sürüm
  reddi, kaldırma.

5.4 çalışmasında arayüz testlerinde **aralıklı bir zaman aşımı** bulundu (5.3.1'de de vardı; kapsam ölçümü
altında iki çalıştırmadan birinde): önceki testlerin Tk nesneleri, testin aynı süreçteki sunucu iş parçacığında
çöp toplanınca her değişken ana döngüyü bekletiyor, girişteki bir sunucu isteği istemcinin 4 sn sınırını aşıyor
ve istemci kendini çevrimdışı sayıyordu. Arayüz testlerinde otomatik çöp toplama kapatıldı (test sonunda ana iş
parçacığında toplanır) ve kapanan pencerenin bekleyen `after` işleri iptal edilir. Sonrasında kapsam ölçümüyle
art arda üç çalıştırma geçti (her biri 218 yerine 41 sn). Uygulamada tek ana pencere ve sürekli çalışan ana
döngü olduğundan bu durum yalnızca testlerde ortaya çıkar.

Kapsam ölçümü bir de **ortam varsayımı** ortaya çıkardı: `test_tamper_signs_reach_the_audit_log`, testin
izleyicisiz çalıştığını varsayıyordu. Ölçüm aracı izleyici olarak bağlanınca istemci denetimi bunu doğru biçimde
"hata ayıklayıcı bağlı" işareti olarak yakaladı. Test bu varsayımdan bağımsız hale getirildi; program davranışı
doğruydu.

## 5. Sınırlar

- Satır / dal kapsamı, kodun **çalıştırıldığını** gösterir; doğru olduğunu tek başına kanıtlamaz. Doğruluk
  testlerin denetimlerine (assert) ve izlenebilirlik tablosundaki gereksinimlere dayanır.
- Windows'ta testler ve kurulum betikleri her gönderimde çalışır, ancak kapsam yalnızca Linux'ta ölçülür.
- Mutasyon testi (testlerin hatayı gerçekten yakalayıp yakalamadığının ölçümü) yapılmadı. Bu çalışmadaki iki
  güvenlik düzeltmesi ve izlenebilirlik denetimi için, testin düzeltmeden önce başarısız olduğu elle gösterildi.

## 6. Yeniden üretme

```bash
pip install -r requirements-dev.txt coverage
export GOKVATAN_TEST_PG=postgresql://kullanici:parola@127.0.0.1:5432/veritabani   # isteğe bağlı
python -m coverage run -m pytest tests
GOKVATAN_GUI_TESTS=1 xvfb-run -a python -m coverage run --append -m pytest tests/test_gui.py
python -m coverage json -o coverage.json
python .github/scripts/kapsam_raporu.py coverage.json --esik havacilik=85 sunucu=85 erisim=80 uygulama=80 arayuz=50
python -m coverage html            # htmlcov/index.html: satır satır görünüm
```
