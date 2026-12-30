# İstasyon kurulumu

Bu belge GÖKVATAN'ın personelin kullandığı bilgisayarlara (istasyonlara) kurulmasını anlatır. Merkezi sunucunun
kurulumu için `docs/SUNUCU_KURULUM.md`, istasyonun işletim sistemi sıkılaştırması için `docs/ISTEMCI_KORUMASI.md`.

## Özet

| | Windows 10/11 | Linux (Ubuntu, Debian, RHEL ailesi) |
|---|---|---|
| Kurulum programı | `GOKVATAN-Kurulum-<sürüm>.exe` (çift tıklama; Python içinde) | — |
| Sihirbaz | `KURULUM.cmd` (çift tıklama) | `./kurulum.sh` |
| Betik | `deploy\windows\install-client.ps1` | `deploy/linux/install-client.sh` |
| Program | `C:\Program Files\GOKVATAN\surumler\<sürüm>` | `/opt/gokvatan/surumler/<sürüm>` |
| Etkin sürüm | `C:\Program Files\GOKVATAN\guncel.json` | `/opt/gokvatan/guncel.json` |
| Python ortamı | `C:\Program Files\GOKVATAN\venv` (kurulum programıyla Python da `...\GOKVATAN\python`) | `/opt/gokvatan/venv` |
| İstasyon ayarı (bilgisayar geneli) | `C:\ProgramData\GOKVATAN\station.json` | `/etc/gokvatan/station.json` |
| Personel verisi | `Belgeler\GOKVATAN` (her kullanıcı) | `~/GOKVATAN` (her kullanıcı) |
| Başlatma | Başlat menüsü / masaüstü kısayolu | `gokvatan` komutu / uygulama menüsü |
| Kaldırma | Ayarlar → Uygulamalar → GÖKVATAN → Kaldır | `install-client.sh --uninstall` |
| Otomatik güncelleme | "GOKVATAN Güncelleme" zamanlanmış görevi | `gokvatan-guncelleme.timer` |

Sihirbaz da betik de:

- Programı yalnızca yöneticinin yazabileceği bir klasöre kurar; personel programı değiştiremez.
- Python'u `-E -s` ile başlatır: `PYTHONPATH` gibi ortam değişkenleri ve kullanıcının kendi paketleri yok
  sayılır, programa dışarıdan kod yüklenemez.
- İstasyonda sunucu kodunu kurmaz (gerekmez).
- Sonunda kurulumun **program özetini** yazar. Sunucu, `GOKVATAN_CLIENT_CHECK=enforce` kipinde yalnızca
  onaylı özetle oturum açtırır; aynı sürümün değiştirilmemiş her kurulumunda özet aynıdır.
- Yeniden çalıştırıldığında programı günceller: yalnızca değişen dosyalar kopyalanır (aşağıda *Güncelleme ve
  disk kullanımı*).
- İlerlemeyi `[adım/toplam] açıklama` satırlarıyla yazar (sihirbaz ilerleme çubuğunu bunlardan çizer).

## Windows kurulum programı (önerilen)

`GOKVATAN-Kurulum-<sürüm>.exe` tek dosyadır; bilinen Windows kurulum penceresiyle kurar. Python, Tkinter ve
programın kullandığı kütüphaneler (Pillow, ReportLab, pygame) dosyanın içindedir: bilgisayarda Python kurulu
olması, internet ya da komut satırı gerekmez. Windows 10/11, 64 bit; yönetici onayı (UAC) istenir.

Pencereler: **Hoş geldiniz** (yeni kurulum ya da "5.5.1 kurulu, 5.6.0 sürümüne güncellenecek") → **Klasör**
(varsayılan `C:\Program Files\GOKVATAN`; güncellemede sorulmaz) → **Bağlantı** (*Bağımsız: veriler bu
bilgisayarda* / *Merkezi sunucuya bağlı*; istasyon zaten bir sunucuya bağlıysa *Mevcut bağlantıyı koru* /
*Başka bir merkezi sunucuya bağla*) → **Merkezi sunucu** (adres ve istasyon anahtarı) → **Kök sertifika**
(isteğe bağlı) → **Seçenekler** (masaüstü kısayolu; otomatik güncelleme, yalnızca sunucuya bağlı istasyonda) →
**Kurulmaya hazır** (seçimlerin özeti) → **Kuruluyor** → **GÖKVATAN kuruldu** (*GÖKVATAN'ı şimdi başlat*).

Kurulum programı yalnızca bir taşıyıcıdır: Python'u `C:\Program Files\GOKVATAN\python` klasörüne koyar, asıl
kurulumu bu belgedeki `install-client.ps1` betiği yapar (sürümlü yerleşim, izinler, kısayollar, Uygulamalar
kaydı, otomatik güncelleme görevi). Bağımlılıklar exe'nin içindeki paketlerden kurulur, paket deposuna
bağlanılmaz. Betiğin çıktısı `C:\ProgramData\GOKVATAN\kurulum-gunlugu.txt` dosyasına yazılır.

**Güncelleme:** yeni sürümün kurulum programı çalıştırılır. Klasör sorulmaz, istasyon ayarı (sunucu bağlantısı),
masaüstü kısayolu ve otomatik güncelleme seçimi korunur. Python değişmediyse Python dosyalarına hiç dokunulmaz;
programdan yalnızca değişen dosyalar yazılır (aşağıda *Güncelleme ve disk kullanımı*). Aynı sürümün exe'si
yeniden çalıştırılırsa program "güncel" bulunur, dosya kopyalanmaz. Daha yeni bir sürüm kuruluyken eski sürümün
exe'si çalıştırılırsa geri dönüş için onay istenir (varsayılan *Hayır*). Merkezi sunucuya bağlı istasyonlarda
sonraki sürümler otomatik güncellemeyle de gelir; exe'yi yeniden çalıştırmak gerekmez.

**Kurulum başarısız olursa** önceki sürüm çalışmaya devam eder; pencere hatayı ve günlük dosyasının yolunu
gösterir. Kurulum programı betiğin çıkış kodunun yanında kurulumun sonucunu da (etkin sürüm kaydı, başlatıcı,
Python ortamı) denetler.

**Kaldırma:** Ayarlar → Uygulamalar → GÖKVATAN → Kaldır. Python dahil kurulum klasörü silinir; istasyon ayarı
ve personel verileri korunur.

**Toplu (sessiz) kurulum** (Grup İlkesi, Intune, Configuration Manager):

```
GOKVATAN-Kurulum-5.6.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=C:\kurulum\gokvatan.log
    [/SUNUCU=https://gv-sunucu.kurum.local:8790 /ANAHTARDOSYASI=C:\kurulum\OPS-01.anahtar]
    [/KOKSERTIFIKA=C:\kurulum\kok.crt] [/OTOMATIKGUNCELLEME=1] [/MASAUSTU=0] [/ESKISURUM=1]
```

| Parametre | Anlamı |
|---|---|
| `/SUNUCU=` | Merkezi sunucu adresi (verilmezse bağımsız kurulur ya da mevcut bağlantı korunur) |
| `/ANAHTARDOSYASI=` | İstasyon anahtarını içeren dosya. Anahtar komut satırında verilmez: komut satırı günlüklere ve süreç listesine düşer |
| `/KOKSERTIFIKA=` | Kurumun kök sertifikası (isteğe bağlı) |
| `/OTOMATIKGUNCELLEME=1` / `0` | Sunucudan otomatik güncelleme görevi |
| `/MASAUSTU=1` / `0` | Tüm kullanıcıların masaüstüne kısayol |
| `/ESKISURUM=1` | Daha yeni sürüm kuruluyken eski sürüme onaysız dönülür |

Çıkış kodları: `0` kuruldu; `10` kurulum betiği başarısız; `11` betik bitti ama kurulum eksik; diğerleri Inno
Setup kodlarıdır (ör. `1`: başlatılamadı veya eski sürüm onaylanmadı, `5`: kullanıcı iptal etti).

**İmza ve doğrulama:** Kurulum programı kod imzalama sertifikasıyla imzalanmamıştır; Windows SmartScreen ilk
açılışta "Windows bilgisayarınızı korudu" uyarısı gösterebilir (*Ek bilgi → Yine de çalıştır*). Dosyanın
yanındaki `.sha256` dosyasındaki özet `Get-FileHash GOKVATAN-Kurulum-5.6.0.exe` çıktısıyla karşılaştırılmalıdır.
Kurumsal dağıtımda exe kurumun kod imzalama sertifikasıyla imzalanmalıdır (`signtool sign`).

**Üretim:** `deploy\windows\build-exe.ps1` (Windows, Python 3.11+ ile): Python çalışma ortamını, program
dosyalarını, paketleri ve görselleri `deploy\windows\exe_hazirla.py` ile hazırlar; Inno Setup derleyicisini
(sabit sürüm, SHA-256 denetimiyle, kurulum gerektirmeden) indirir ve `deploy\windows\gokvatan.iss` betiğini
derler. Her gönderimde otomatik testte exe Windows'ta derlenir; internetsiz kurulur, yeniden çalıştırılır,
sunucuya bağlanır, bir sonraki sürümün exe'siyle güncellenir ve kaldırılır (`.github/scripts/windows-exe.ps1`).

## Kurulum sihirbazı (kurulum klasöründen)

Kurulum programı yerine kaynak klasörden de kurulabilir (Linux'ta tek yol budur). Kurulum dosyalarının
bulunduğu klasörde:

- **Windows**: `KURULUM.cmd` çift tıklanır, yönetici onayı (UAC) verilir.
- **Linux**: `./kurulum.sh` çalıştırılır; masaüstünde yönetici parolası sorulur (pkexec, yoksa sudo).

Sihirbaz adımları: **Hoş geldiniz** (kurulacak sürüm, bu bilgisayarda kurulu sürüm) → **Kurulum türü**
(istasyon / merkezi sunucu) → **Klasör** (gerekli ve boş alan; klasörde kurulu sürüm varsa işlem
"5.4.0 -> 5.5.0 güncelleme" olarak gösterilir) → **Bağlantı** (bağımsız ya da merkezi sunucu: adres, istasyon
anahtarı, kök sertifika, *Bağlantıyı sına*) → **Seçenekler** (masaüstü kısayolu, otomatik güncelleme) →
**Özet** → **Kurulum** (ilerleme çubuğu, *Ayrıntıları göster* ile betiğin tüm çıktısı) → **Tamamlandı**
(*GÖKVATAN'ı şimdi başlat*; program yönetici olmayan kullanıcı hesabıyla açılır). Merkezi sunucu seçilirse
*Bağlantı* ve *Seçenekler* yerine *Sunucu ayarları* (veritabanı, TLS sertifikası, Windows'ta NSSM, hizmeti
başlat) gelir ve `install-server` betiği çalışır.

Kurulum başarısız olursa etkin sürüm değişmez; sihirbaz hata satırlarını ve günlüğün son satırlarını gösterir,
*Geri* ile ayarlar düzeltilip yeniden denenebilir, günlük dosyaya kaydedilebilir. İstasyon anahtarı ve veritabanı
parolası günlükte gizlenir.

Sihirbaz yalnızca bir arayüzdür: aynı kurulum aşağıdaki betiklerle komut satırından (ve Grup İlkesi, Intune,
Configuration Manager, Ansible ile toplu olarak) yapılır.

**Python yoksa (Windows):** `KURULUM.cmd` önce Python 3.11+ arar. Bulamazsa ve kurulum klasöründe (veya
`kurulum\` altında) python.org'dan indirilmiş `python-3.12.x-amd64.exe` varsa, dosyanın Python Software
Foundation imzasını doğrular ve Python'u tüm kullanıcılar için, Tcl/Tk ile, sessizce kurar. İnternetten bir şey
indirilmez; ağı kapalı istasyonlar için Python kurulum dosyası USB'deki kurulum klasörüne konur.

**İmza uyarısı:** `KURULUM.cmd` ve betikler kod imzalama sertifikasıyla imzalanmadığı için Windows SmartScreen
ilk açılışta uyarı gösterebilir. Kurum içi dağıtımda betikler kurumun kod imzalama sertifikasıyla imzalanmalı
(`Set-AuthenticodeSignature`) ya da dağıtım aracıyla çalıştırılmalıdır.

## Güncelleme ve disk kullanımı

Her sürüm `surumler/<sürüm>` altında kendi klasöründedir; hangisinin çalışacağını `guncel.json` belirler.
Güncelleme (sihirbaz, betik ya da otomatik güncelleme):

1. Yeni sürümün dosya listesi (`manifest.json`: her dosyanın SHA-256 özeti ve boyutu) okunur.
2. Yeni sürüm ayrı bir klasöre hazırlanır. **Özeti aynı olan dosyalar kopyalanmaz**: önceki sürümdeki dosyaya
   sabit bağlantı (hard link) verilir, diskte ikinci kez yer tutmaz. Yalnızca değişen dosyalar kaynaktan alınır
   (merkezi sunucudan güncellemede yalnızca bunlar ağdan iner, sıkıştırılarak).
3. Kullanılan her yerel dosyanın özeti yeniden hesaplanır; değiştirilmiş (kurcalanmış) bir dosya yeni sürüme
   taşınmaz, kaynaktan temizi alınır ve "onarıldı" olarak bildirilir.
4. Hazırlanan klasörün tamamı dosya listesine karşı doğrulanır (fazla dosya da hatadır); bağımlılıklar yalnızca
   `requirements.txt` değiştiyse ve önbelleksiz kurulur; Python dosyaları önceden derlenir.
5. `guncel.json` tek adımda (atomik) değiştirilir. Açık program etkilenmez; program yeniden açıldığında yeni sürüm
   başlar. Açık programın durum çubuğunda "Yeni sürüm X kuruldu; program yeniden açıldığında başlar" görünür.
6. **Etkin sürüm ve bir önceki sürüm saklanır**, daha eskileri silinir. Böylece disk kullanımı en çok iki sürüm
   kadardır; değişmeyen dosyalar paylaşıldığı için pratikte bir sürüm + değişen dosyalar kadardır.

Herhangi bir adım başarısız olursa yarım klasör silinir, etkin sürüm değişmez. Aynı anda iki güncelleme
çalışmaz (kilit dosyası). Her işlem `guncelleme.jsonl` günlüğüne yazılır (günlük 256 KB'ı aşınca kısaltılır).

```bash
# Durum: etkin sürüm, önceki sürüm, disk kullanımı (sabit bağlantılar bir kez sayılır), son işlemler
gokvatan --kurulum durum
# Bir önceki sürüme dönüş (program yeniden açıldığında önceki sürüm başlar)
sudo gokvatan --kurulum geri-al
```

Windows'ta aynı komutlar: `"C:\Program Files\GOKVATAN\venv\Scripts\python.exe" -E -s
"C:\Program Files\GOKVATAN\baslat.pyw" --kurulum durum` (geri alma yönetici komut isteminde).

Örnek ölçüm (78 dosya, 2,4 MB program; tek dosyası değişen yeni sürüm): alınan 2 dosya (10,9 KB), değişmeyen
76 dosya yeniden kullanıldı; iki sürüm diskte 7,9 MB yerine 4,0 MB.

### Merkezi sunucudan otomatik güncelleme

Merkezi sunucu, kendi kurulumundaki istasyon dosyalarını (aynı sürüm) istasyonlara dağıtır
(`/v2/update/manifest`, `/v2/update/file/<özet>`; istasyon anahtarı gerekir, sunucu kodu dağıtılmaz). Sunucu
yeni sürüme yükseltildiğinde istasyonlar da kendiliğinden yükselir:

- Kurulumda `-AutoUpdate` / `--auto-update` (sihirbazda *Merkezi sunucudan otomatik güncelle*) verilirse
  denetim **açılıştan 3 dakika sonra ve her gün 03:30'da** (20 dakikaya kadar rastgele gecikmeyle) çalışır:
  Windows'ta SYSTEM hesabıyla "GOKVATAN Güncelleme" zamanlanmış görevi, Linux'ta `gokvatan-guncelleme.timer`.
- Elle: `sudo gokvatan --kurulum guncelle --sunucu`.
- Sunucudaki sürüm istasyondakinden eskiyse güncelleme yapılmaz (geri dönüş yalnızca `geri-al` ile, bilinçli).
- İstasyona inen dosyalar sunucunun program özetini taşır; sunucu kendi özetini her zaman onaylı saydığı için
  `GOKVATAN_CLIENT_CHECK=enforce` kipinde de güncellenen istasyonlar oturum açabilir.
- Sunucuda `GOKVATAN_UPDATE=off` ile dağıtım kapatılır.

## Gereksinim: Python 3.11+

- **Windows**: python.org kurulum programında *Install Python for all users* ve *tcl/tk and IDLE* seçilir.
  Yalnızca bir kullanıcı için kurulmuş Python reddedilir (diğer personel çalıştıramaz).
- **Ubuntu / Debian**: `sudo apt install python3 python3-venv python3-tk`
- **RHEL / Rocky / Alma**: `sudo dnf install python3.11 python3.11-tkinter`

## Windows

Yönetici PowerShell'inde, GÖKVATAN klasörünün içinden:

```powershell
# Merkezi sunucuya bağlı istasyon, sunucudan otomatik güncelleme (önerilen)
powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 `
    -Server https://gv-sunucu.kurum.local:8790 -Key <istasyon-anahtarı> -Ca C:\kurulum\kok.crt -AutoUpdate

# Yerel mod (tek bilgisayar)
powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1

# Kaldırma (istasyon ayarı ve personel verileri korunur); Ayarlar > Uygulamalar > Kaldır da aynısını yapar
powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 -Uninstall
```

Diğer seçenekler: `-InstallDir`, `-Python`, `-NoDesktopShortcut`. Kurulum Ayarlar → Uygulamalar listesine
"GÖKVATAN" olarak (sürüm, yayıncı, boyut) kaydedilir; kaldırma betiği `kaldir.ps1` olarak kurulum klasörüne
kopyalanır.

İzinler dil bağımsız hesap kimlikleriyle (SID) verilir; Türkçe Windows'ta da (*Yöneticiler*, *Kullanıcılar*)
doğru çalışır. Çok sayıda istasyon için betik, Grup İlkesi başlangıç betiği veya Intune / Configuration Manager
ile dağıtılabilir.

## Linux

```bash
sudo ./deploy/linux/install-client.sh --server https://gv-sunucu.kurum.local:8790 \
     --key <istasyon-anahtarı> --ca /yol/kok.crt --auto-update
sudo ./deploy/linux/install-client.sh                  # yerel mod
sudo ./deploy/linux/install-client.sh --uninstall
```

## Bilgisayar geneli istasyon ayarı

Kurulumda `-Server` / `--server` verilirse sunucu adresi, istasyon anahtarı ve kök sertifika bilgisayar geneline
yazılır. Bu dosya varsa:

- Bilgisayardaki tüm personel aynı ayarı kullanır; her kullanıcı için ayrı ayar gerekmez.
- *İstasyon ve sunucu bağlantısı* ekranı ayarı gösterir ve bağlantıyı sınatır, ama değiştirmez (personel
  istasyonu başka bir sunucuya yönlendiremez).
- Dosya bozuksa program açılmaz ve bilgi işlem birimine başvurulmasını ister (yerel moda düşüp verileri
  sunucudan ayırmaz).

Ayar dosyasının biçimi:

```json
{"mode": "server", "url": "https://gv-sunucu.kurum.local:8790", "key": "<istasyon-anahtarı>", "ca": "<kök sertifika yolu>"}
```

İstasyon anahtarı bilgisayarı tanıtır, tek başına oturum açtırmaz (personel ayrıca sicil ve PIN ile girer).
Anahtar iptal edildiğinde (`--remove-station`) istasyon sunucuya bağlanamaz; yeni anahtarla kurulum yeniden
çalıştırılır.

## Uçuş tarifesi: dosya veya servis

Kaynak tanımlanmadıkça program yerleşik örnek uçuşları gösterir. Tarife bağlandığında örnek uçuşlar kalkar, yerlerine
tarifedeki uçuşlar gelir; istasyonda elle girilmiş planlar kalır.

1. Yönetici veya siber güvenlik sorumlusu olarak **Dosya → Tarife kaynağı** penceresini açın.
2. Tarifenin ait olduğu meydanın kodunu girin (ör. `ESB`) ve kaynağı seçin:
   - **Dosya**: işletme veri tabanının (AODB) ya da tarife programının düzenli olarak yazdığı CSV veya JSON dosyası.
     Ağ paylaşımı olabilir. Dosya 5 saniyede bir denetlenir, değişince okunur. Excel dosyası (`.xlsx`) okunmaz; *CSV
     UTF-8* olarak kaydedilmelidir.
   - **Servis**: CSV veya JSON veren HTTP(S) adresi; seçilen aralıkla sorulur. Erişim anahtarı yalnızca `https://`
     adresine gönderilir. Başlık adı boşsa `Authorization: Bearer <anahtar>` kullanılır.
3. **Kaynağı sına** okunan uçuşları, atlanan satırları ve nedenlerini gösterir. En yakın uçuşların saatlerini
   denetleyin: kaynaktaki saatler UTC ise bunu seçin. Tanınmayan sütunlar **Sütun eşlemesi** ile elle bağlanır.
4. **Kaydet ve uygula**. Değişiklik hemen uygulanır ve denetim kaydına yazılır.

**Gerekli bilgiler:** uçuş numarası, planlanan saat ve yön + karşı meydan (ya da kalkış ve varış meydanı). İsteğe bağlı:
tarih, tahmini ve gerçekleşen saat, uçak tipi, tescil, çağrı işareti, terminal, kapı, park, bant, durum, rötar,
açıklama. Tarih yoksa bugün kabul edilir. Örnek:

```
Tarih;Uçuş No;Yön;Meydan;Planlanan;Tahmini;Gerçekleşen;Uçak Tipi;Kapı;Park;Bant;Durum
30.12.2026;GV 101;Gidiş;IST;14:35;15:10;;A21N;104;7;;Rötarlı
```

Denemek için penceredeki **Örnek dosya oluştur** düğmesi, saatleri şimdiye göre ayarlanmış uydurma uçuşlardan bir dosya
üretir. Komut satırı: `python -m gokvatan.schedule --ornek ornek.csv --meydan ESB`, `--sina tarife.csv`.

**Kesinti.** Dosya kaybolur, bozulur, boşalır, belirlenen süreden uzun yenilenmez ya da servis yanıt vermezse son tarife
ekranda kalır ve **TARİFE GÜNCEL DEĞİL** uyarısı verilir.

**Haritadaki konum.** Gözetim kaynağı yoksa havadaki tarife uçuşları saatlerinden hesaplanan **tahmini** konumla (kesikli
sembol ve haritada uyarı yazısı) gösterilir; çatışma, yakıt ve saha uyarısına girmez. ADS-B alıcısı bağlıysa konum
alıcıdan gelir ve tarife uçuşu çağrı işaretiyle eşleştirilir. Kaynakta çağrı işareti yoksa uçuş numarasından türetilir
(`TK1846` → `THY1846`); havayolu farklı bir çağrı işareti kullanıyorsa eşleşme olmaz, bu durumda çağrı işareti sütunu
eklenmelidir.

**Bilgisayar geneli ayar.** `trafik.json` gibi, istasyon ayarıyla aynı klasöre `tarife.json` konur:

```json
{"source": "file", "home": "ESB", "file": "//sunucu/tarife/gunluk.csv", "tz": "TR", "max_age_min": 60}
```

Servis için: `{"source": "http", "home": "ESB", "url": "https://tarife.ornek-havalimani.local/v1/flights",
"header": "X-API-Key", "token": "…", "interval": 60}`. Anahtar bu dosyada açık durur ve istasyon kullanıcısı
okuyabilir: yalnızca tarifeyi okuyabilen ayrı bir anahtar kullanın.

## Gerçek trafik: ADS-B alıcısı

Varsayılan trafik kaynağı dahili simülasyondur. Gerçek trafik için kurum ağında bir ADS-B alıcısı (1090 MHz anten,
RTL-SDR veya eşdeğer alıcı ve **dump1090** / **readsb** gibi bir çözücü) gerekir. Program alıcıya yalnızca okumak
için bağlanır.

1. Alıcıda SBS-1 (BaseStation) çıkışını açın. readsb için: `--net --net-sbs-port 30003`. dump1090 türevlerinde
   bu port genellikle varsayılan olarak açıktır. Alternatif: çözücünün web arayüzündeki
   `http://<alıcı>:8080/data/aircraft.json` adresi.
2. İstasyondan bağlantıyı deneyin (veri akıyorsa `MSG,` ile başlayan satırlar görünür):
   - Linux: `nc <alıcı> 30003 | head`
   - Windows PowerShell: `Test-NetConnection <alıcı> -Port 30003`
3. GÖKVATAN'da yönetici veya siber güvenlik sorumlusu olarak **Dosya → Trafik kaynağı** penceresini açın,
   "ADS-B alıcısı (SBS, TCP)" seçip adres ve portu girin, **Kaynağı sına** ile veri geldiğini görün,
   **Kaydet ve uygula**. Değişiklik hemen uygulanır ve denetim kaydına yazılır.
4. Doğrulama için "Gelen veriyi kaydet" açılabilir. Kayıtlar veri klasöründeki `gozetim_kayitlari/` altına
   yazılır (her 256 MB'da yeni dosya).

Durum çubuğundaki **Trafik kaynağı** alanı iz sayısını ve son verinin yaşını gösterir. 10 saniye veri gelmezse
alan kırmızıya döner ve uyarı listesinin en üstünde **GÖZETİM VERİSİ YOK** görünür; bağlantı kendiliğinden
yeniden kurulur.

**Plan eşleştirme.** Hava aracının yayınladığı çağrı işareti (ör. `THY1846`) bir uçuş planının *Çağrı işareti*
veya *Uçuş no* alanıyla eşleşirse iz plan kimliğiyle ve rotasıyla gösterilir. Telsiz çağrı adı ("TURKISH 1846")
yayınlanan çağrı işaretiyle eşleşmez; gerçek trafikte plan alanına ICAO çağrı işareti yazılmalıdır.

**Bilgisayar geneli ayar.** Kaynağı bilgi işlem belirleyecekse istasyon ayarıyla aynı klasöre `trafik.json`
konur (`/etc/gokvatan/trafik.json`, `%ProgramData%\GOKVATAN\trafik.json`). Bu dosya varsa pencere ayarı
gösterir, değiştirmez:

```json
{"source": "sbs", "host": "10.20.0.15", "port": 30003, "record": true}
```

Diğer biçimler: `{"source": "json", "url": "http://10.20.0.15:8080/data/aircraft.json"}`,
`{"source": "replay", "file": "/srv/kayitlar/gozetim-20261228-101500.log", "speed": 1}`.

**Alıcısız deneme.** `python -m gokvatan.traffic --ornek-kayit ornek.log --sure 600` dahili uçuşlardan sentetik
bir kayıt üretir; *Kayıttan oynatma* ile açılır. Bu kayıt gerçek trafik değildir.

**Doğrulama (QC K-1).** Gerçek alıcıdan alınan kayıt şu komutla rapora dönüştürülür:

```
python -m gokvatan.surveillance_check gozetim-20261228-101500.log --md rapor.md --csv uyarilar.csv
```

Rapor veri niteliğini (mesaj, iz, konum sıklığı, reddedilen konum, kesintiler), acil durum kodlarını ve sistemin
verdiği her uyarıyı zamanıyla listeler. Bu liste aynı zaman aralığının kurum kayıtlarıyla karşılaştırılır.

> ADS-B verisi kimlik doğrulamasızdır ve yanıltılabilir. GÖKVATAN'daki gözetim görüntüsü karar desteğidir;
> ayırma hizmetinde kurumun onaylı gözetim sisteminin yerine geçmez.

## Kurulumdan sonra

1. Siber güvenlik sorumlusu ilk girişte *Güvenlik operasyon merkezi → Program bütünlüğü → Taban çizgisini
   güncelle* ile taban çizgisi alır.
2. *Program bütünlüğü → İstemci koruması* bölümündeki sıkılaştırma önerileri giderilir (yönetici olmayan hesap,
   uygulama denetimi: `docs/ISTEMCI_KORUMASI.md`).
3. Sürüm güncellemesi: otomatik güncelleme açıksa sunucu yükseltildiğinde istasyonlar kendiliğinden yükselir;
   değilse sihirbaz veya betik yeni sürümün klasöründen yeniden çalıştırılır. Sunucuda `GOKVATAN_MIN_CLIENT`
   tüm istasyonlar güncellendikten sonra yükseltilir.
4. Güncellemeden sonra siber güvenlik sorumlusu taban çizgisini yeniden alır (program dosyaları değiştiği için
   bütünlük denetimi farkları gösterir).
