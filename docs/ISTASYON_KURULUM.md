# İstasyon kurulumu

Bu belge GÖKVATAN'ın personelin kullandığı bilgisayarlara (istasyonlara) kurulmasını anlatır. Merkezi sunucunun
kurulumu için `docs/SUNUCU_KURULUM.md`, istasyonun işletim sistemi sıkılaştırması için `docs/ISTEMCI_KORUMASI.md`.

## Özet

| | Windows 10/11 | Linux (Ubuntu, Debian, RHEL ailesi) |
|---|---|---|
| Betik | `deploy\windows\install-client.ps1` | `deploy/linux/install-client.sh` |
| Program | `C:\Program Files\GOKVATAN\app` | `/opt/gokvatan/app` |
| Python ortamı | `C:\Program Files\GOKVATAN\venv` | `/opt/gokvatan/venv` |
| İstasyon ayarı (bilgisayar geneli) | `C:\ProgramData\GOKVATAN\station.json` | `/etc/gokvatan/station.json` |
| Personel verisi | `Belgeler\GOKVATAN` (her kullanıcı) | `~/GOKVATAN` (her kullanıcı) |
| Başlatma | Başlat menüsü / masaüstü kısayolu | `gokvatan` komutu / uygulama menüsü |

Her iki betik de:

- Programı yalnızca yöneticinin yazabileceği bir klasöre kurar; personel programı değiştiremez.
- Python'u `-E -s` ile başlatır: `PYTHONPATH` gibi ortam değişkenleri ve kullanıcının kendi paketleri yok
  sayılır, programa dışarıdan kod yüklenemez.
- İstasyonda sunucu kodunu kurmaz (gerekmez).
- Sonunda kurulumun **program özetini** yazar. Sunucu, `GOKVATAN_CLIENT_CHECK=enforce` kipinde yalnızca
  onaylı özetle oturum açtırır; aynı sürümün değiştirilmemiş her kurulumunda özet aynıdır.
- Yeniden çalıştırıldığında programı günceller (önce yeni klasöre kurar, sonra yer değiştirir).

## Gereksinim: Python 3.11+

- **Windows**: python.org kurulum programında *Install Python for all users* ve *tcl/tk and IDLE* seçilir.
  Yalnızca bir kullanıcı için kurulmuş Python reddedilir (diğer personel çalıştıramaz).
- **Ubuntu / Debian**: `sudo apt install python3 python3-venv python3-tk`
- **RHEL / Rocky / Alma**: `sudo dnf install python3.11 python3.11-tkinter`

## Windows

Yönetici PowerShell'inde, GÖKVATAN klasörünün içinden:

```powershell
# Merkezi sunucuya bağlı istasyon (önerilen)
powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 `
    -Server https://gv-sunucu.kurum.local:8790 -Key <istasyon-anahtarı> -Ca C:\kurulum\kok.crt

# Yerel mod (tek bilgisayar)
powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1

# Kaldırma (istasyon ayarı ve personel verileri korunur)
powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 -Uninstall
```

İzinler dil bağımsız hesap kimlikleriyle (SID) verilir; Türkçe Windows'ta da (*Yöneticiler*, *Kullanıcılar*)
doğru çalışır. Çok sayıda istasyon için betik, Grup İlkesi başlangıç betiği veya Intune / Configuration Manager
ile dağıtılabilir.

## Linux

```bash
sudo ./deploy/linux/install-client.sh --server https://gv-sunucu.kurum.local:8790 \
     --key <istasyon-anahtarı> --ca /yol/kok.crt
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
3. Sürüm güncellemesinde betik yeni sürümle yeniden çalıştırılır; sunucuda `GOKVATAN_MIN_CLIENT` tüm
   istasyonlar güncellendikten sonra yükseltilir.
