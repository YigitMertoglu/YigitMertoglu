<#
.SYNOPSIS
    GÖKVATAN istasyon (istemci) kurulumu — Windows 10/11

.DESCRIPTION
    Yönetici PowerShell'inde, GÖKVATAN klasörünün içinden çalıştırılır:

      powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1
      powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 `
          -Server https://gv-sunucu.kurum.local:8790 -Key <istasyon-anahtarı> -Ca C:\kurulum\kok.crt
      powershell -ExecutionPolicy Bypass -File deploy\windows\install-client.ps1 -Uninstall

    Yapılanlar:
      * Program "C:\Program Files\GOKVATAN\app" altına kopyalanır. Yöneticiler ve SYSTEM tam yetkili,
        kullanıcılar yalnızca okuyup çalıştırabilir (izinler dil bağımsız SID'lerle verilir).
      * "C:\Program Files\GOKVATAN\venv" içinde Python sanal ortamı ve bağımlılıklar (pillow, reportlab).
      * Başlat menüsü ve ortak masaüstünde kısayol: pythonw -E -s (PYTHONPATH vb. ortam değişkenleri ve kullanıcı
        site-packages yok sayılır).
      * -Server verilirse istasyon ayarı bilgisayar geneline yazılır (%ProgramData%\GOKVATAN\station.json);
        personel uygulamadan değiştiremez.
    Personel verileri her kullanıcının Belgeler\GOKVATAN klasöründe tutulur.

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
    Fail 'Kurulum yönetici olarak çalıştırılmalı (PowerShell > Yönetici olarak çalıştır).'
}

$Src = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$MachineDir = Join-Path $env:ProgramData 'GOKVATAN'
$StartMenuLink = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\GOKVATAN.lnk'
$DesktopLink = Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk'

if ($Uninstall) {
    foreach ($p in @($InstallDir, $StartMenuLink, $DesktopLink)) {
        if (Test-Path $p) { Remove-Item -Recurse -Force $p }
    }
    Write-Host "GÖKVATAN kaldırıldı. İstasyon ayarı ($MachineDir\station.json) ve kullanıcı verileri (Belgeler\GOKVATAN) korunur."
    exit 0
}

if (-not (Test-Path (Join-Path $Src 'main.py'))) { Fail "Betik GÖKVATAN klasörünün içinden çalıştırılmalı ($Src)." }

if ($Server) {
    if ($Server -notmatch '^https?://') { Fail '-Server http:// veya https:// ile başlamalı.' }
    if ($Key.Length -lt 20) { Fail '-Server ile birlikte -Key (istasyon anahtarı) verilmeli.' }
    if ($Ca -and -not (Test-Path $Ca)) { Fail "Kök sertifika bulunamadı: $Ca" }
    if ($Server -match '^http://') { Write-Host 'UYARI: Sunucu adresi şifrelenmemiş (http). Yalnızca kapalı test ağında kullanın.' -ForegroundColor Yellow }
}

# --- Python 3.11+ (Tkinter ile, tüm kullanıcılar için kurulmuş)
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

Write-Host "Kaynak  : $Src"
Write-Host "Kurulum : $InstallDir"
Write-Host "Python  : $PyExe"

# --- Program dosyaları: önce yeni klasöre, sonra yer değiştirme
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$New = Join-Path $InstallDir 'app.yeni'
if (Test-Path $New) { Remove-Item -Recurse -Force $New }
New-Item -ItemType Directory -Force -Path $New | Out-Null
foreach ($f in @('main.py', 'admin_app.py', 'cockpit_bridge.py', 'requirements.txt')) {
    Copy-Item (Join-Path $Src $f) $New
}
foreach ($d in @('gokvatan', 'cockpit_ai', 'avionics')) {
    Copy-Item -Recurse (Join-Path $Src $d) $New
}
Get-ChildItem -Path $New -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
$serverCode = Join-Path $New 'cockpit_ai\server'
if (Test-Path $serverCode) { Remove-Item -Recurse -Force $serverCode }   # istasyonda sunucu kodu gerekmez

# --- Sanal ortam ve bağımlılıklar
$Venv = Join-Path $InstallDir 'venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $VPy)) {
    & $PyExe -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail 'Sanal ortam oluşturulamadı.' }
}
& $VPy -m pip install --quiet --disable-pip-version-check --upgrade pip
& $VPy -m pip install --quiet --disable-pip-version-check -r (Join-Path $New 'requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'Bağımlılıklar kurulamadı (ağ / vekil sunucu ayarlarını denetleyin).' }

$App = Join-Path $InstallDir 'app'
if (Test-Path $App) {
    try {
        Remove-Item -Recurse -Force $App
    } catch {
        Fail 'Eski sürüm kaldırılamadı; GÖKVATAN açıksa kapatıp kurulumu yeniden çalıştırın.'
    }
}
Move-Item $New $App
& $VPy -m compileall -q $App | Out-Null

# Simge: logodan kare .ico üretilir (pillow sanal ortamda kurulu)
$Icon = Join-Path $InstallDir 'gokvatan.ico'
$iconScript = @'
import sys
from PIL import Image
src, dst = sys.argv[1], sys.argv[2]
im = Image.open(src).convert('RGBA')
side = max(im.size)
canvas = Image.new('RGBA', (side, side), (0, 0, 0, 0))
canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
canvas.save(dst, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
'@
$iconPy = Join-Path $env:TEMP 'gokvatan_simge.py'
Set-Content -Path $iconPy -Value $iconScript -Encoding ASCII
try {
    & $VPy -E -s $iconPy (Join-Path $App 'gokvatan\assets\logo_light.png') $Icon
    if ($LASTEXITCODE -ne 0) { $Icon = '' }
} catch {
    $Icon = ''                      # simge yoksa kısayol Python simgesiyle oluşturulur
}
Remove-Item $iconPy -ErrorAction SilentlyContinue

Set-ReadOnlyForUsers $InstallDir

# --- Kısayollar
$Pyw = Join-Path $Venv 'Scripts\pythonw.exe'
$shell = New-Object -ComObject WScript.Shell
foreach ($link in @($StartMenuLink, $DesktopLink)) {
    $s = $shell.CreateShortcut($link)
    $s.TargetPath = $Pyw
    $s.Arguments = '-E -s "' + (Join-Path $App 'main.py') + '"'
    $s.WorkingDirectory = $App
    $s.Description = 'GÖKVATAN - Uçuş Operasyon ve Emniyet Sistemi'
    if ($Icon) { $s.IconLocation = "$Icon,0" }
    $s.Save()
}

# --- Bilgisayar geneli istasyon ayarı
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
}

Write-Host ''
& $VPy -E -s (Join-Path $App 'main.py') --client-digest
Write-Host ''
Write-Host 'Kurulum tamamlandı. GÖKVATAN, Başlat menüsünden veya masaüstündeki kısayoldan açılır.'
Write-Host 'Siber güvenlik sorumlusu ilk girişte: Güvenlik operasyon merkezi > Program bütünlüğü > Taban çizgisini güncelle.'
