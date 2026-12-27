# İstemci koruması

Bu belge, istasyon bilgisayarlarındaki GÖKVATAN programının yetkisiz değişikliğe karşı nasıl korunduğunu ve
kurulumda nelerin yapılması gerektiğini anlatır.

## Yaklaşım

GÖKVATAN istemci tarafında **çekirdek sürücüsü kullanmaz**. Çekirdek düzeyinde çalışan hile önleme
sürücüleri bilgisayarın tamamına tam yetkiyle erişir; bir hata tüm sistemi çökertebilir ve kendisi saldırı
yüzeyi olur. Havalimanı gibi kesintisiz çalışması gereken ortamlarda bu risk kabul edilmez. Koruma üç
katmanda yapılır:

| Katman | Ne yapar | Nerede |
|---|---|---|
| 1. Sunucu yetkisi | Yetki, kayıt sahipliği, kayıt zinciri, dört göz ilkesi ve hız sınırı sunucuda uygulanır. İstemci değiştirilse bile yetkisi olmayan işlemi yapamaz, başkasının kaydını değiştiremez, kayıt silemez. | Merkezi sunucu |
| 2. İşletim sistemi | Kurulum klasörü yalnızca okunur; yalnızca onaylı program çalıştırılabilir; personel yönetici hakkıyla çalışmaz. | İstasyon bilgisayarı (bu belge) |
| 3. İstemci denetimi | Program sürümünü, program özetini ve kurcalama işaretlerini oturum açarken sunucuya bildirir. Sunucu eski veya onaysız programı reddedebilir ve sapmaları kayda geçirir. | Program + sunucu |

Asıl güvenlik sınırı 1. ve 2. katmandır. 3. katman **istemcinin kendi bildirimine** dayanır: kazara değişen,
eski kalan veya özensizce kurcalanan kurulumları yakalar ve iz bırakır. Bilinçli olarak değiştirilmiş bir
istemci yanlış özet bildirebilir; buna karşı koruma 2. katmandır.

## İstemci denetimi (3. katman)

### Program özeti

Program özeti, kurulu program dosyalarının (`main.py`, `admin_app.py`, `cockpit_bridge.py`, `gokvatan/`,
`cockpit_ai/`, `avionics/` altındaki `.py` ve `.json` dosyaları; sunucu kodu hariç) SHA-256 özetlerinden
türetilen tek bir değerdir. Aynı sürümün değiştirilmemiş her kurulumunda aynıdır.

```bash
python main.py --client-digest
```

### Kurcalama işaretleri

| İşaret | Anlamı |
|---|---|
| `debugger` | Programa hata ayıklayıcı veya izleyici bağlı |
| `env:PYTHONPATH` vb. | Python'a dışarıdan kod yükleten ortam değişkeni tanımlı (`PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONINSPECT`, `PYTHONHOME`, `PYTHONBREAKPOINT`) |
| `foreign_module:<paket>` | Program paketi kurulum klasörü dışından yüklenmiş |
| `baseline` | Program dosyaları, siber güvenlik sorumlusunun aldığı taban çizgisinden farklı |

Ayrıca kurulum sıkılaştırma eksikleri bildirilir (kurcalama değildir, yapılandırma önerisidir): kurulum
klasörü kullanıcı tarafından yazılabilir, program yönetici haklarıyla çalışıyor.

Bu bilgiler *Güvenlik operasyon merkezi → Program bütünlüğü → İstemci koruması* bölümünde görünür.

### Sunucu ayarları

| Değişken | Değer | Etki |
|---|---|---|
| `GOKVATAN_MIN_CLIENT` | ör. `5.1.0` | Daha eski programla oturum açılamaz (HTTP 426). Güncelleme sonrasında eski istasyonları devre dışı bırakmak için. |
| `GOKVATAN_CLIENT_CHECK` | `report` (varsayılan) | Onaysız veya değiştirilmiş program kayda geçer (`CLIENT_INTEGRITY`), değiştirilmiş program için bilgi güvenliği birimine bildirim gider; oturum açılır. |
| | `enforce` | Yalnızca onaylı program özetiyle oturum açılır (HTTP 403). |
| | `off` | Özet denetlenmez (en düşük sürüm yine uygulanır). |
| `GOKVATAN_CLIENT_DIGESTS` | özet listesi (virgülle) | Ek onaylı özetler. Sunucunun kendi kurulumunun özeti her zaman onaylıdır. |

Kademeli geçiş için önerilen sıra: önce `report` ile bir hafta çalışın, *Tehdit analizi*nde *Onaysız istemci
programı* bulgusu kalmayınca `enforce`'a geçin. Sürüm güncellemesinde yeni sürümün özeti sunucuya eklenir,
tüm istasyonlar güncellenince `GOKVATAN_MIN_CLIENT` yeni sürüme çekilir.

Aynı istasyonun aynı bulgusu saatte bir kez kayda geçer (denetim kaydı şişmez). `enforce` kipinde reddedilen
tekrar denemeler giriş hız sınırına takılır.

## İşletim sistemi sıkılaştırması (2. katman)

### Ortak ilkeler

1. Program, personelin yazamadığı bir klasöre kurulur (Windows: `C:\Program Files\GOKVATAN`, Linux:
   `/opt/gokvatan`, sahibi root / Administrators, diğerlerine yalnızca okuma ve çalıştırma). Kurulum betikleri
   (`deploy/windows/install-client.ps1`, `deploy/linux/install-client.sh`; `docs/ISTASYON_KURULUM.md`) bunu,
   Python'un `-E -s` ile başlatılmasını ve personelin değiştiremediği bilgisayar geneli istasyon ayarını yapar.
2. Personel hesapları **yönetici olmayan** standart hesaplardır.
3. Veri klasörü (`GOKVATAN_HOME`) programdan ayrıdır; personel yalnızca buraya yazabilir.
4. Python yorumlayıcısı da yalnızca okunur bir klasördedir; personelin `pip install` yapması engellenir.
5. Kurulum sonrasında siber güvenlik sorumlusu *Program bütünlüğü → Taban çizgisini güncelle* ile taban
   çizgisi alır.

### Windows: AppLocker

AppLocker, Windows 10/11 Enterprise ve Education ile Windows Server'da bulunur (Grup İlkesi:
*Bilgisayar Yapılandırması → Windows Ayarları → Güvenlik Ayarları → Uygulama Denetimi İlkeleri → AppLocker*).

1. *Yürütülebilir dosya kuralları* için varsayılan kuralları oluşturun (Program Files ve Windows klasörleri
   herkese açık, her yer yöneticilere açık).
2. Python yorumlayıcısı için **yol kuralı** ekleyin: `C:\Program Files\Python312\*` — İzin ver — Herkes.
3. *Komut dosyası kuralları*nda yalnızca `C:\Program Files\GOKVATAN\*` yoluna izin verin.
4. Kullanıcı profili klasörlerinde (`%USERPROFILE%`, `%TEMP%`) çalıştırmaya izin veren kural bırakmayın.
5. Önce *Yalnızca denetle* kipinde açın, olay günlüğünü (*Uygulamalar ve Hizmetler Günlükleri → Microsoft →
   Windows → AppLocker*) bir hafta izleyin, sonra *Kuralları uygula*ya geçin.
6. `Application Identity` (AppIDSvc) hizmetinin otomatik başladığından emin olun.

Not: AppLocker `.py` dosyalarının yorumlayıcıya verilmesini değil yorumlayıcının çalıştırılmasını denetler;
`.py` dosyalarının korunması 1. ortak ilkeyle (yazılamaz kurulum klasörü) sağlanır.

### Windows: WDAC (App Control for Business)

Daha güçlü seçenektir: Windows'un kendi özelliğidir (ek sürücü kurulmaz), işletim sistemi tarafından uygulanır;
imzalı ilke kullanıldığında yerel yönetici de ilkeyi kaldıramaz.

1. Referans istasyonu kurun (Windows, Python, GÖKVATAN, yazıcı sürücüleri).
2. PowerShell (yönetici): `New-CIPolicy -Level Publisher -Fallback Hash -UserPEs -ScanPath "C:\" -FilePath
   C:\wdac\gokvatan.xml`
3. Denetim kipinde dağıtın (`Set-RuleOption -FilePath C:\wdac\gokvatan.xml -Option 3`), olayları
   (*CodeIntegrity → Operational*) izleyin.
4. Sorun kalmayınca denetim kipini kaldırın (`Set-RuleOption ... -Option 3 -Delete`), ikiliye çevirip
   (`ConvertFrom-CIPolicy`) Grup İlkesi veya Intune ile dağıtın.

Python betikleri WDAC kapsamında değildir; burada da kurulum klasörünün yazılamaz olması esastır.

### Linux: dosya izinleri ve fapolicyd

```bash
sudo chown -R root:root /opt/gokvatan && sudo chmod -R go-w /opt/gokvatan
sudo dnf install fapolicyd                                   # RHEL / Rocky / Alma
sudo fapolicyd-cli --file add /opt/gokvatan/                 # program dosyalarını güven veritabanına ekle
sudo fapolicyd-cli --update
sudo systemctl enable --now fapolicyd
```

`fapolicyd`, yorumlayıcının açtığı dosyaları da denetleyebildiği için Python betikleri için en uygun
araçtır: güven veritabanında olmayan betiklerin çalıştırılması kural setiyle engellenebilir. Dağıtımın
varsayılan kural setini (`/etc/fapolicyd/rules.d/`) inceleyin ve önce `permissive = 1` ile deneyin
(`/etc/fapolicyd/fapolicyd.conf`); olayları `fapolicyd --debug-deny` ile izleyin. Program güncellemesinden
sonra güven veritabanı yeniden güncellenir.

### Linux: SELinux / AppArmor

- **SELinux** (RHEL ailesi): kurulum klasörüne `usr_t` bağlamı verin (`semanage fcontext -a -t usr_t
  "/opt/gokvatan(/.*)?" && restorecon -Rv /opt/gokvatan`); personel hesaplarını `user_u` SELinux
  kullanıcısına eşleyin (`semanage login -a -s user_u <hesap>`). `user_u` kullanıcıları `sudo`/`su`
  kullanamaz ve ev klasöründen çalıştırma kısıtlanabilir (`setsebool -P user_exec_content off`).
- **AppArmor** (Ubuntu / Debian / SUSE): GÖKVATAN için ayrı bir Python kurulumu (ör. `/opt/gokvatan/python`)
  kullanın ve yalnızca onun için profil oluşturun (`aa-genprof`; sistemdeki diğer Python kullanımları
  etkilenmez). Kurulum klasörüne yalnızca okuma (`/opt/gokvatan/** r,`), veri klasörüne okuma-yazma izni
  verin; önce `aa-complain`, sorun kalmayınca `aa-enforce` kipine alın.

### Kiosk kurulumu (önerilir)

Operasyon istasyonlarında personel yalnızca GÖKVATAN'ı kullanır:

- Windows: *Atanmış Erişim* (Assigned Access) / çok uygulamalı kiosk; oturum açılınca GÖKVATAN başlar.
- Linux: yalnızca GÖKVATAN'ı başlatan ayrı bir masaüstü oturumu (ör. `cage` veya küçük bir pencere
  yöneticisi ile otomatik başlatma), USB depolama aygıtları `usbguard` ile kısıtlanır.

## Bilinen sınırlar

- İstemci denetimi istemcinin kendi bildirimidir; donanım kök güveni (TPM tabanlı uzaktan doğrulama)
  kullanılmaz. Gerekiyorsa kurum cihaz yönetimi (Intune cihaz uyumluluğu, Linux'ta Keylime) ile tamamlanır.
- Program özeti Python kaynak dosyalarını kapsar; Python yorumlayıcısının ve kütüphanelerin bütünlüğü işletim
  sistemi paket yöneticisi ve uygulama denetimiyle sağlanır.
- Hata ayıklayıcı tespiti Python düzeyindedir; yerel (native) hata ayıklayıcılar tespit edilmez, buna karşı
  koruma yönetici olmayan hesap ve uygulama denetimidir.
