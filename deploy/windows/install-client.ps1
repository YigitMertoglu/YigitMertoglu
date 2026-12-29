<#
.SYNOPSIS
    GÖKVATAN istasyon (istemci) kurulumu — Windows 10/11

.DESCRIPTION
    Yönetici PowerShell'inde, GÖKVATAN klasörünün içinden çalıştırılır:

      powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1
      powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 `
          -Server https://gv-sunucu.ornek-havalimani.local:8790 -Key <istasyon-anahtarı> -Ca C:\kurulum\kok.crt `
          [-AutoUpdate]
      powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 -Uninstall

    Kurulum programı (GOKVATAN-Kurulum-<sürüm>.exe) bu betiği kendi içindeki Python ile çalıştırır:
      -Python "<kurulum>\python\python.exe" -Wheels <paket klasörü> (internet gerekmez).

    Yapılanlar:
      * Program "C:\Program Files\GOKVATAN\surumler\<sürüm>" altına kurulur (gokvatan.kurulum motoru); etkin
        sürüm guncel.json'dadır. Yeni sürümün klasöründen yeniden çalıştırmak güncellemedir: yalnızca değişen
        dosyalar kopyalanır, değişmeyenler önceki sürüme sabit bağlantıyla (NTFS hard link) bağlanır; etkin ve
        bir önceki sürüm dışındakiler silinir. Yöneticiler ve SYSTEM tam yetkili, kullanıcılar yalnızca okuyup
        çalıştırabilir (izinler dil bağımsız SID'lerle verilir).
      * "C:\Program Files\GOKVATAN\venv" içinde Python sanal ortamı; bağımlılıklar (pillow, reportlab) yalnızca
        liste değiştiğinde ve önbelleksiz kurulur. -Wheels verilirse paketler yalnızca o klasörden kurulur
        (internetsiz kurulum). Sanal ortamın dayandığı Python değişmişse sanal ortam yeniden oluşturulur.
      * Başlat menüsü ve ortak masaüstünde kısayol: pythonw -E -s baslat.pyw (PYTHONPATH vb. ortam değişkenleri
        ve kullanıcı site-packages yok sayılır).
      * Ayarlar > Uygulamalar listesine "GÖKVATAN" kaydı (sürüm, yayıncı, boyut, Kaldır düğmesi).
      * -Server verilirse istasyon ayarı bilgisayar geneline yazılır (%ProgramData%\GOKVATAN\station.json);
        personel uygulamadan değiştiremez.
      * -AutoUpdate: "GOKVATAN Güncelleme" zamanlanmış görevi (SYSTEM; açılıştan 3 dk sonra ve her gün 03:30)
        merkezi sunucudaki sürümü denetler, yalnızca değişen dosyaları alır. Açık program etkilenmez; yeniden
        açıldığında yeni sürüm başlar.
    Personel verileri her kullanıcının Belgeler\GOKVATAN klasöründe tutulur.
    İlerleme satırları "[adım/toplam] açıklama" biçimindedir (kurulum sihirbazı bunları okur).

    Python 3.11+ "tüm kullanıcılar için" ve Tcl/Tk ile kurulmuş olmalıdır (python.org kurulum programında
    "Install Python for all users" ve "tcl/tk and IDLE").
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:ProgramFiles 'GOKVATAN'),
    [string]$Python = '',
    [string]$Server = '',
    [string]$Key = '',
    [string]$Ca = '',
    [string]$Wheels = '',
    [switch]$AutoUpdate,
    [switch]$NoDesktopShortcut,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
try {
    [Console]::OutputEncoding = [Text.Encoding]::UTF8    # Python çıktısı (UTF-8) Türkçe karakterleriyle görünsün
} catch {
    Write-Verbose 'Konsol kodlaması değiştirilemedi.'
}

function Fail([string]$Message) {
    Write-Host "HATA: $Message" -ForegroundColor Red
    exit 1
}

$Steps = 6
function Step([int]$N, [string]$Text) {
    Write-Host "[$N/$Steps] $Text"
}

# Dil bağımsız hesap kimlikleri: Yöneticiler, SYSTEM, Kullanıcılar
$SidAdmins = '*S-1-5-32-544'
$SidSystem = '*S-1-5-18'
$SidUsers  = '*S-1-5-32-545'

function Set-FolderAcl([string]$Path, [string[]]$Grants) {
    # İzinler yalnızca klasöre yazılır (devralma kapatılır, (OI)(CI) ile alt öğelere devredilir); içerideki dosya
    # ve klasörler /reset ile yalnızca devralan izinlere döndürülür. /T ile her dosyaya (OI)(CI) izni vermek
    # dosyalarda boş izin listesi bırakır: dosyaya kimse erişemez.
    & icacls $Path /inheritance:r /grant:r @Grants /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "Klasör izinleri ayarlanamadı: $Path" }
    if (Get-ChildItem -LiteralPath $Path -Force | Select-Object -First 1) {
        & icacls (Join-Path $Path '*') /reset /T /C /Q | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "Alt öğelerin izinleri ayarlanamadı: $Path" }
    }
}

function Set-ReadOnlyForUsers([string]$Path) {
    Set-FolderAcl $Path @("${SidAdmins}:(OI)(CI)F", "${SidSystem}:(OI)(CI)F", "${SidUsers}:(OI)(CI)RX")
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    if ($Uninstall) {
        # Ayarlar > Uygulamalar > Kaldır yükseltilmemiş çalıştırır: yönetici onayı (UAC) istenip yeniden başlatılır
        $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Uninstall',
                     '-InstallDir', "`"$InstallDir`"")
        try {
            $p = Start-Process -FilePath 'powershell.exe' -ArgumentList $argList -Verb RunAs -Wait -PassThru
            exit $p.ExitCode
        } catch {
            Fail 'Kaldırma için yönetici onayı verilmedi.'
        }
    }
    Fail 'Kurulum yönetici olarak çalıştırılmalı (PowerShell > Yönetici olarak çalıştır).'
}

$Src = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$MachineDir = Join-Path $env:ProgramData 'GOKVATAN'
$StartMenuLink = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\GOKVATAN.lnk'
$DesktopLink = Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk'
$UninstallKey = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GOKVATAN'
$TaskName = 'GOKVATAN Güncelleme'

function Remove-UpdateTask {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
}

if ($Uninstall) {
    Remove-UpdateTask
    foreach ($p in @($StartMenuLink, $DesktopLink, $UninstallKey)) {
        if (Test-Path $p) { Remove-Item -Recurse -Force $p }
    }
    if (Test-Path $InstallDir) {
        # Bu betiğin kopyası (kaldir.ps1) kurulum klasöründe olabilir: PowerShell betiği belleğe yüklediği için
        # silinebilir. Açık bir GÖKVATAN penceresi dosyaları kilitliyse kullanıcı uyarılır.
        try {
            Remove-Item -Recurse -Force $InstallDir
        } catch {
            Fail "Kurulum klasörü tümüyle silinemedi ($InstallDir); açık GÖKVATAN pencerelerini kapatıp yeniden deneyin."
        }
    }
    Write-Host "GÖKVATAN kaldırıldı. İstasyon ayarı ($MachineDir\station.json) ve kullanıcı verileri (Belgeler\GOKVATAN) korunur."
    exit 0
}

if (-not (Test-Path (Join-Path $Src 'gokvatan\kurulum\motor.py'))) { Fail "Betik GÖKVATAN klasörünün içinden çalıştırılmalı ($Src)." }

if ($Server) {
    if ($Server -notmatch '^https?://') { Fail '-Server http:// veya https:// ile başlamalı.' }
    if ($Key.Length -lt 20) { Fail '-Server ile birlikte -Key (istasyon anahtarı) verilmeli.' }
    if ($Ca -and -not (Test-Path $Ca)) { Fail "Kök sertifika bulunamadı: $Ca" }
    if ($Server -match '^http://') { Write-Host 'UYARI: Sunucu adresi şifrelenmemiş (http). Yalnızca kapalı test ağında kullanın.' -ForegroundColor Yellow }
}
$StationFile = Join-Path $MachineDir 'station.json'
if ($AutoUpdate -and -not $Server) {
    $managed = $false
    if (Test-Path $StationFile) {
        try { $managed = ((Get-Content $StationFile -Raw -Encoding UTF8 | ConvertFrom-Json).mode -eq 'server') } catch { $managed = $false }
    }
    if (-not $managed) { Fail '-AutoUpdate yalnızca merkezi sunucuya bağlı istasyonda kullanılır (-Server ile).' }
}

# --- Python 3.11+ (Tkinter ile, tüm kullanıcılar için kurulmuş)
Step 1 'Python denetleniyor'
function Find-Python([string[]]$Command) {
    $exe = $Command[0]
    $rest = @()
    if ($Command.Length -gt 1) { $rest = $Command[1..($Command.Length - 1)] }
    try {
        $out = & $exe @rest -c 'import sys, tkinter; print(sys.executable); sys.exit(sys.version_info < (3, 11))' 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return ([string]($out | Select-Object -Last 1)).Trim() }
    } catch {
        return $null
    }
    return $null
}

$PyExe = $null
if ($Python) {
    $PyExe = Find-Python @($Python)
} else {
    foreach ($candidate in @(@('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'), @('python'))) {
        $PyExe = Find-Python $candidate
        if ($PyExe) { break }
    }
}
if (-not $PyExe) { Fail 'Python 3.11+ (Tkinter ile) bulunamadı. python.org kurulumunda "tcl/tk" seçilmeli.' }
$profilesRoot = Split-Path $env:PUBLIC -Parent
if ($PyExe.StartsWith($profilesRoot, [StringComparison]::OrdinalIgnoreCase)) {
    Fail "Python yalnızca bir kullanıcı için kurulmuş ($PyExe). Diğer personel çalıştıramaz; Python'u 'Install for all users' ile yeniden kurun."
}

if ($Wheels) {
    if (-not (Test-Path (Join-Path $Wheels '*.whl'))) { Fail "Paket klasöründe .whl dosyası yok: $Wheels" }
    # pip ve kurulum motorunun çağırdığı pip yalnızca bu klasörü kullanır; paket deposuna bağlanılmaz.
    $env:PIP_NO_INDEX = '1'
    $env:PIP_FIND_LINKS = (Resolve-Path $Wheels).Path
    Write-Host "Paketler: $env:PIP_FIND_LINKS (internet kullanılmaz)"
}

Write-Host "Kaynak  : $Src"
Write-Host "Kurulum : $InstallDir"
Write-Host "Python  : $PyExe"

# --- Sanal ortam (sürümler arasında ortak)
Step 2 'Python sanal ortamı hazırlanıyor'
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$Venv = Join-Path $InstallDir 'venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'
$VenvCfg = Join-Path $Venv 'pyvenv.cfg'
if ((Test-Path $VPy) -and (Test-Path $VenvCfg)) {
    # Sanal ortam başka bir Python'a dayanıyorsa (ör. önce sistem Python'uyla kurulup sonra kurulum programıyla
    # güncellendiyse ya da o Python kaldırıldıysa) yeniden oluşturulur.
    # Python'un ana sürümü değiştiyse (ör. 3.12 -> 3.13) derlenmiş paketler uyumsuz olur; o durumda da yenilenir.
    $cfg = Get-Content $VenvCfg -Encoding UTF8
    $homeLine = $cfg | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1
    $verLine = $cfg | Where-Object { $_ -match '^\s*version(_info)?\s*=' } | Select-Object -First 1
    $venvHome = if ($homeLine) { ($homeLine -split '=', 2)[1].Trim().TrimEnd('\') } else { '' }
    $venvVer = if ($verLine -and $verLine -match '=\s*(\d+\.\d+)') { $Matches[1] } else { '' }
    $pyHome = (Split-Path $PyExe -Parent).TrimEnd('\')
    $pyVer = ([string](& $PyExe -c "import sys; print('%d.%d' % sys.version_info[:2])")).Trim()
    if ($venvHome -ne $pyHome -or $venvVer -ne $pyVer) {
        Write-Host "Sanal ortam başka bir Python'a dayanıyor ($venvHome, $venvVer); yeniden oluşturuluyor."
        try {
            Remove-Item -Recurse -Force $Venv
        } catch {
            Fail "Sanal ortam silinemedi; açık GÖKVATAN pencerelerini kapatıp yeniden deneyin ($Venv)."
        }
    }
}
if (-not (Test-Path $VPy)) {
    & $PyExe -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail 'Sanal ortam oluşturulamadı.' }
    & $VPy -m pip install --quiet --no-cache-dir --disable-pip-version-check --upgrade pip
    if ($LASTEXITCODE -ne 0) { Write-Host 'UYARI: pip güncellenemedi; sanal ortamdaki sürümle devam ediliyor.' -ForegroundColor Yellow }
    # Yeni sanal ortama bağımlılıklar hemen kurulur: kurulu sürümün bağımlılık listesi değişmediyse kurulum motoru
    # pip'i çağırmaz.
    & $VPy -m pip install --quiet --no-cache-dir --disable-pip-version-check -r (Join-Path $Src 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { Fail 'Bağımlılıklar kurulamadı (paket deposuna veya paket klasörüne erişim?).' }
}

# --- Program dosyaları: yeni sürüm ayrı klasöre hazırlanır, doğrulanır, sonra etkinleştirilir (yarım kurulum
#     kalmaz). Değişmeyen dosyalar kopyalanmaz; bağımlılıklar yalnızca liste değiştiyse kurulur.
Step 3 'Program dosyaları kuruluyor (yalnızca değişenler)'
$New = Join-Path $InstallDir 'app.yeni'                  # 5.4 ve öncesinin yarım kalmış klasörü
if (Test-Path $New) { Remove-Item -Recurse -Force $New }
Push-Location $Src
try {
    & $VPy -E -s -m gokvatan.kurulum kur --hedef $InstallDir --kaynak $Src
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($code -ne 0) { Fail 'Program dosyaları kurulamadı (ayrıntı yukarıda).' }
$Pointer = Get-Content (Join-Path $InstallDir 'guncel.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$Cur = Join-Path $InstallDir $Pointer.klasor
$Launcher = Join-Path $InstallDir 'baslat.pyw'

Step 4 'İzinler, kısayollar ve Uygulamalar kaydı'
# Simge: .ico uygulama simgesinden üretilir (pillow sanal ortamda kurulu). Dosya adı 5.5.0'dakinden farklıdır:
# Windows simgeleri dosya yoluna göre önbellekte tutar, aynı ad eski simgeyi göstermeye devam ederdi.
$Icon = Join-Path $InstallDir 'gokvatan-simge.ico'
$iconScript = @'
import sys
from PIL import Image
src, dst = sys.argv[1], sys.argv[2]
im = Image.open(src).convert('RGBA')
im.save(dst, sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (256, 256)])
'@
$iconPy = Join-Path $env:TEMP 'gokvatan_simge.py'
Set-Content -Path $iconPy -Value $iconScript -Encoding ASCII
try {
    & $VPy -E -s $iconPy (Join-Path $Cur 'gokvatan\assets\gokvatan_simge.png') $Icon
    if ($LASTEXITCODE -ne 0) { $Icon = '' }
} catch {
    $Icon = ''                      # simge yoksa kısayol Python simgesiyle oluşturulur
}
Remove-Item $iconPy -ErrorAction SilentlyContinue
if ($Icon) { Remove-Item -LiteralPath (Join-Path $InstallDir 'gokvatan.ico') -Force -ErrorAction SilentlyContinue }

# Kaldırma betiği kurulum klasörüne kopyalanır (Ayarlar > Uygulamalar > Kaldır bunu çalıştırır)
$UninstallScript = Join-Path $InstallDir 'kaldir.ps1'
Copy-Item -LiteralPath $PSCommandPath -Destination $UninstallScript -Force

Set-ReadOnlyForUsers $InstallDir

# --- Kısayollar
$Pyw = Join-Path $Venv 'Scripts\pythonw.exe'
$shell = New-Object -ComObject WScript.Shell
$links = @($StartMenuLink)
if ($NoDesktopShortcut) {
    if (Test-Path $DesktopLink) { Remove-Item -Force $DesktopLink }
} else {
    $links += $DesktopLink
}
foreach ($link in $links) {
    $s = $shell.CreateShortcut($link)
    $s.TargetPath = $Pyw
    $s.Arguments = '-E -s "' + $Launcher + '"'
    $s.WorkingDirectory = $InstallDir
    $s.Description = 'GÖKVATAN - Uçuş Operasyon ve Emniyet Sistemi'
    if ($Icon) { $s.IconLocation = "$Icon,0" }
    $s.Save()
}

# --- Ayarlar > Uygulamalar kaydı
$status = (& $VPy -E -s $Launcher --kurulum durum --hedef $InstallDir --json) -join "`n" | ConvertFrom-Json
$venvBytes = (Get-ChildItem -LiteralPath $Venv -Recurse -File -Force -ErrorAction SilentlyContinue |
              Measure-Object -Property Length -Sum).Sum
# Kurulum programının getirdiği Python kurulum klasörünün içindeyse (<kurulum>\python) boyuta o da girer.
$pyDir = Split-Path $PyExe -Parent
$pyBytes = 0
if ($pyDir.StartsWith($InstallDir.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    $pyBytes = (Get-ChildItem $pyDir -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
}
$sizeKb = [int][Math]::Ceiling(([double]$status.disk_fiziksel + [double]$venvBytes + [double]$pyBytes) / 1024)
$uninstallCmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + $UninstallScript + '" -Uninstall -InstallDir "' + $InstallDir + '"'
New-Item -Path $UninstallKey -Force | Out-Null
$props = [ordered]@{
    DisplayName = 'GÖKVATAN'
    DisplayVersion = [string]$status.etkin
    Publisher = 'Quinta Software Inc.'
    InstallLocation = $InstallDir
    UninstallString = $uninstallCmd
    QuietUninstallString = $uninstallCmd
    Comments = 'Uçuş Operasyon ve Emniyet Sistemi (istasyon)'
}
if ($Icon) { $props['DisplayIcon'] = $Icon }
foreach ($k in $props.Keys) { New-ItemProperty -Path $UninstallKey -Name $k -Value $props[$k] -PropertyType String -Force | Out-Null }
New-ItemProperty -Path $UninstallKey -Name 'EstimatedSize' -Value $sizeKb -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $UninstallKey -Name 'NoModify' -Value 1 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $UninstallKey -Name 'NoRepair' -Value 1 -PropertyType DWord -Force | Out-Null

# --- Bilgisayar geneli istasyon ayarı
Step 5 'İstasyon ayarı'
if ($Server) {
    New-Item -ItemType Directory -Force -Path $MachineDir | Out-Null
    $caDst = ''
    if ($Ca) {
        $caDst = Join-Path $MachineDir 'kok.crt'
        Copy-Item $Ca $caDst -Force
    }
    $cfg = [ordered]@{ mode = 'server'; url = $Server.TrimEnd('/'); key = $Key; ca = $caDst } | ConvertTo-Json
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText((Join-Path $MachineDir 'station.json'), $cfg, $utf8NoBom)
    Set-ReadOnlyForUsers $MachineDir
    Write-Host "İstasyon ayarı yazıldı: $MachineDir\station.json (kullanıcılar değiştiremez)"
} else {
    Write-Host 'İstasyon ayarı değiştirilmedi.'
}

# --- Otomatik güncelleme (merkezi sunucudan)
Step 6 'Otomatik güncelleme'
if ($AutoUpdate) {
    $action = New-ScheduledTaskAction -Execute $VPy -Argument ('-E -s "' + $Launcher + '" --kurulum guncelle --sunucu') -WorkingDirectory $InstallDir
    $atBoot = New-ScheduledTaskTrigger -AtStartup
    $atBoot.Delay = 'PT3M'
    $daily = New-ScheduledTaskTrigger -Daily -At '03:30' -RandomDelay (New-TimeSpan -Minutes 20)
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
        -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 7
    $taskPrincipal = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($atBoot, $daily) -Settings $settings `
        -Principal $taskPrincipal -Description 'GÖKVATAN istasyon güncellemesi: merkezi sunucudan, yalnızca değişen dosyalar.' `
        -Force | Out-Null
    Write-Host "Otomatik güncelleme açık: '$TaskName' zamanlanmış görevi (açılıştan 3 dk sonra ve her gün 03:30)."
} else {
    Remove-UpdateTask
    Write-Host 'Otomatik güncelleme kapalı (güncellemek için bu betik yeni sürümün klasöründen yeniden çalıştırılır).'
}

Write-Host ''
& $VPy -E -s $Launcher --kurulum durum --hedef $InstallDir
Write-Host ''
Push-Location $InstallDir
try {
    & $VPy -E -s $Launcher --client-digest
} finally {
    Pop-Location
}
Write-Host ''
Write-Host 'Kurulum tamamlandı. GÖKVATAN, Başlat menüsünden veya masaüstündeki kısayoldan açılır.'
Write-Host 'Siber güvenlik sorumlusu ilk girişte: Güvenlik operasyon merkezi > Program bütünlüğü > Taban çizgisini güncelle.'
