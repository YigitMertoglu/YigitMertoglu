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

## Kurulumdan sonra

1. Siber güvenlik sorumlusu ilk girişte *Güvenlik operasyon merkezi → Program bütünlüğü → Taban çizgisini
   güncelle* ile taban çizgisi alır.
2. *Program bütünlüğü → İstemci koruması* bölümündeki sıkılaştırma önerileri giderilir (yönetici olmayan hesap,
   uygulama denetimi: `docs/ISTEMCI_KORUMASI.md`).
3. Sürüm güncellemesinde betik yeni sürümle yeniden çalıştırılır; sunucuda `GOKVATAN_MIN_CLIENT` tüm
   istasyonlar güncellendikten sonra yükseltilir.
