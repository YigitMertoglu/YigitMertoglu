<#
.SYNOPSIS
    GÖKVATAN merkezi sunucusu — Windows hizmeti olarak kurulum (NSSM ile)

.DESCRIPTION
    Yönetici PowerShell'inde, GÖKVATAN klasörünün içinden çalıştırılır. NSSM (nssm.cc) ayrıca indirilir.

      powershell -ExecutionPolicy Bypass -File deploy\windows\install-server.ps1 `
          -Nssm C:\araclar\nssm.exe -DbUrl 'postgresql://gokvatan:<parola>@db-sunucu:5432/gokvatan' `
          -Cert C:\kurulum\sunucu.crt -KeyFile C:\kurulum\sunucu.key -Start
      powershell -ExecutionPolicy Bypass -File deploy\windows\install-server.ps1 -Uninstall

    Yapılanlar:
      * Program "C:\Program Files\GOKVATAN-Sunucu" (yalnızca yöneticiler yazabilir), sanal ortam ve sunucu
        bağımlılıkları.
      * Veri klasörü "C:\ProgramData\GOKVATAN-Sunucu": SQLite veritabanı (PostgreSQL kullanılmıyorsa), SMTP ayarı,
        yedekler, günlükler. Yalnızca yöneticiler, SYSTEM ve hizmet hesabı (LOCAL SERVICE) erişir.
      * Ayarlar "sunucu.env" dosyasında (veritabanı parolası dahil); hizmet ortam değişkenleri kayıt defterinde
        diğer kullanıcılarca okunabildiği için parola oraya yazılmaz.
      * "GOKVATAN-Sunucu" hizmeti LOCAL SERVICE hesabıyla, otomatik başlar; günlük, hizmet başlarken 10 MB'ı
        aşmışsa döndürülür.
        nssm.exe kurulum klasörüne kopyalanır: hizmetin çalıştırdığı dosya, yalnızca yöneticilerin yazabildiği yerde
        durur (indirilen klasör silinebilir).
      * Gelen bağlantı için güvenlik duvarı kuralı (yalnızca etki alanı ve özel ağ profilleri).
      * Yönetim komutu: "C:\Program Files\GOKVATAN-Sunucu\gokvatan-sunucu.cmd" (ör. --add-station OPS-01).
#>
[CmdletBinding()]
param(
    [string]$Nssm = '',
    [string]$InstallDir = (Join-Path $env:ProgramFiles 'GOKVATAN-Sunucu'),
    [string]$DataDir = (Join-Path $env:ProgramData 'GOKVATAN-Sunucu'),
    [string]$Python = '',
    [string]$DbUrl = '',
    [string]$Cert = '',
    [string]$KeyFile = '',
    [int]$Port = 8790,
    [string]$ServiceName = 'GOKVATAN-Sunucu',
    [switch]$Start,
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

$SidAdmins = '*S-1-5-32-544'
$SidSystem = '*S-1-5-18'
$SidUsers = '*S-1-5-32-545'
$SidLocalService = '*S-1-5-19'

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Fail 'Kurulum yönetici olarak çalıştırılmalı.'
}
$InstalledNssm = Join-Path $InstallDir 'nssm.exe'
if (-not $Nssm) { $Nssm = $InstalledNssm }
if (-not (Test-Path $Nssm)) { Fail "NSSM bulunamadı: $Nssm (https://nssm.cc adresinden indirilir; -Nssm ile yolunu verin)." }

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

function Stop-GvService([string]$Name, [int]$Seconds = 30) {
    # Hizmeti durdurur; süre içinde durmazsa süreç ağacını sonlandırır (güncelleme ve kaldırma takılmasın).
    $s = Get-Service -Name $Name -ErrorAction SilentlyContinue
    if (-not $s -or $s.Status -eq 'Stopped') { return }
    if ($s.Status -ne 'StopPending') { $s.Stop() }
    try {
        $s.WaitForStatus('Stopped', [TimeSpan]::FromSeconds($Seconds))
    } catch {
        $procId = (Get-CimInstance Win32_Service -Filter "Name='$Name'").ProcessId
        Write-Host "UYARI: hizmet $Seconds sn içinde durmadı; süreç ağacı sonlandırılıyor (PID $procId)." -ForegroundColor Yellow
        if ($procId) { & taskkill /PID $procId /T /F | Out-Null }
        $s.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(20))
    }
}

function Invoke-Nssm {
    & $Nssm @args | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "NSSM komutu başarısız: $($args -join ' ')" }
}

$svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue

if ($Uninstall) {
    if ($svc) {
        Stop-GvService $ServiceName
        Invoke-Nssm remove $ServiceName confirm
    }
    Get-NetFirewallRule -DisplayName 'GOKVATAN sunucusu' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
    Write-Host "Hizmet ve program kaldırıldı. Veri klasörü ($DataDir) korunur; yedeğini aldıktan sonra elle silinebilir."
    exit 0
}

$Src = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not (Test-Path (Join-Path $Src 'gokvatan_server.py'))) { Fail "Betik GÖKVATAN klasörünün içinden çalıştırılmalı ($Src)." }
if (($Cert -and -not $KeyFile) -or ($KeyFile -and -not $Cert)) { Fail '-Cert ve -KeyFile birlikte verilmeli.' }
if ($Cert -and -not ((Test-Path $Cert) -and (Test-Path $KeyFile))) { Fail 'Sertifika veya anahtar dosyası bulunamadı.' }

# --- Python 3.11+
$PyExe = $null
$candidates = @()
if ($Python) { $candidates += , @($Python) } else { $candidates += , @('py', '-3.13'); $candidates += , @('py', '-3.12'); $candidates += , @('py', '-3.11'); $candidates += , @('python') }
foreach ($c in $candidates) {
    $exe = $c[0]
    $rest = @()
    if ($c.Length -gt 1) { $rest = $c[1..($c.Length - 1)] }
    try {
        $out = & $exe @rest -c 'import sys; print(sys.executable); sys.exit(sys.version_info < (3, 11))' 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { $PyExe = ([string]($out | Select-Object -Last 1)).Trim(); break }
    } catch {
        continue
    }
}
if (-not $PyExe) { Fail 'Python 3.11 veya üzeri bulunamadı (tüm kullanıcılar için kurulmalı).' }
$profilesRoot = Split-Path $env:PUBLIC -Parent
if ($PyExe.StartsWith($profilesRoot, [StringComparison]::OrdinalIgnoreCase)) {
    Fail "Python yalnızca bir kullanıcı için kurulmuş ($PyExe); hizmet hesabı çalıştıramaz. 'Install for all users' ile kurun."
}

if ($svc) { Stop-GvService $ServiceName }

# --- Program
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$nssmSrc = (Resolve-Path $Nssm).Path
if ($nssmSrc -ne $InstalledNssm) { Copy-Item $nssmSrc $InstalledNssm -Force }
$Nssm = $InstalledNssm
$New = Join-Path $InstallDir 'app.yeni'
if (Test-Path $New) { Remove-Item -Recurse -Force $New }
New-Item -ItemType Directory -Force -Path $New | Out-Null
foreach ($f in @('main.py', 'admin_app.py', 'cockpit_bridge.py', 'gokvatan_server.py', 'requirements.txt', 'requirements-server.txt')) {
    Copy-Item (Join-Path $Src $f) $New
}
foreach ($d in @('gokvatan', 'cockpit_ai', 'avionics', 'docs')) {
    if (Test-Path (Join-Path $Src $d)) { Copy-Item -Recurse (Join-Path $Src $d) $New }
}
Get-ChildItem -Path $New -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force

$Venv = Join-Path $InstallDir 'venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $VPy)) {
    & $PyExe -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail 'Sanal ortam oluşturulamadı.' }
}
& $VPy -m pip install --quiet --disable-pip-version-check --upgrade pip
& $VPy -m pip install --quiet --disable-pip-version-check -r (Join-Path $New 'requirements-server.txt')
if ($LASTEXITCODE -ne 0) { Fail 'Sunucu bağımlılıkları kurulamadı.' }

$App = Join-Path $InstallDir 'app'
if (Test-Path $App) { Remove-Item -Recurse -Force $App }
Move-Item $New $App
& $VPy -m compileall -q $App | Out-Null

# --- Veri klasörü, ayarlar, sertifika
foreach ($d in @($DataDir, (Join-Path $DataDir 'logs'), (Join-Path $DataDir 'tls'), (Join-Path $DataDir 'yedek'))) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}
$certDst = ''
$keyDst = ''
if ($Cert) {
    $certDst = Join-Path $DataDir 'tls\sunucu.crt'
    $keyDst = Join-Path $DataDir 'tls\sunucu.key'
    Copy-Item $Cert $certDst -Force
    Copy-Item $KeyFile $keyDst -Force
}
$EnvFile = Join-Path $DataDir 'sunucu.env'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
if (-not (Test-Path $EnvFile)) {
    $lines = @(
        '# GÖKVATAN sunucu ayarları (hizmet bu dosyayı --env-file ile okur). Ayrıntı: docs\SUNUCU_KURULUM.md',
        "GOKVATAN_HOME=$DataDir",
        'GOKVATAN_HOST=0.0.0.0',
        "GOKVATAN_PORT=$Port",
        '# PostgreSQL (boş bırakılırsa veri klasöründe SQLite)',
        "GOKVATAN_DB_URL=$DbUrl",
        "GOKVATAN_TLS_CERT=$certDst",
        "GOKVATAN_TLS_KEY=$keyDst",
        'GOKVATAN_CLIENT_CHECK=report',
        'GOKVATAN_MIN_CLIENT=',
        'GOKVATAN_CLIENT_DIGESTS='
    )
    [IO.File]::WriteAllText($EnvFile, (($lines -join "`r`n") + "`r`n"), $utf8NoBom)
    Write-Host "Ayar dosyası oluşturuldu: $EnvFile"
} else {
    Write-Host "Ayar dosyası korunuyor: $EnvFile"
}

# Program: kullanıcılar ve hizmet yalnızca okur. Veri: yöneticiler, SYSTEM, hizmet hesabı.
Set-FolderAcl $InstallDir @("${SidAdmins}:(OI)(CI)F", "${SidSystem}:(OI)(CI)F", "${SidUsers}:(OI)(CI)RX", "${SidLocalService}:(OI)(CI)RX")
Set-FolderAcl $DataDir @("${SidAdmins}:(OI)(CI)F", "${SidSystem}:(OI)(CI)F", "${SidLocalService}:(OI)(CI)M")
foreach ($secret in @($EnvFile, $keyDst)) {          # parola ve TLS anahtarı: hizmet yalnızca okur
    if (-not $secret) { continue }
    & icacls $secret /inheritance:r /grant:r "${SidAdmins}:F" "${SidSystem}:F" "${SidLocalService}:R" /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "Dosya izinleri ayarlanamadı: $secret" }
}

# --- Yönetim komutu (yönetici olarak çalıştırılır)
$cmd = @(
    '@echo off',
    'rem GOKVATAN sunucu yonetim komutu (install-server.ps1 ile kuruldu). Ornek: gokvatan-sunucu --list-stations',
    "cd /d `"$App`"",
    "`"$VPy`" -E -s gokvatan_server.py --env-file `"$EnvFile`" %*"
)
[IO.File]::WriteAllText((Join-Path $InstallDir 'gokvatan-sunucu.cmd'), (($cmd -join "`r`n") + "`r`n"), [Text.Encoding]::ASCII)

# --- Hizmet
if (-not $svc) {
    Invoke-Nssm install $ServiceName $VPy
} else {
    # önceki kurulum başka bir nssm.exe ile yapılmış olabilir: hizmet kopyalanan dosyayı çalıştırsın
    Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Services\$ServiceName" -Name ImagePath -Value "`"$InstalledNssm`""
}
Invoke-Nssm set $ServiceName Application $VPy
Invoke-Nssm set $ServiceName AppParameters "-E -s gokvatan_server.py --env-file `"$EnvFile`""
Invoke-Nssm set $ServiceName AppDirectory $App
Invoke-Nssm set $ServiceName DisplayName 'GÖKVATAN merkezi sunucusu'
Invoke-Nssm set $ServiceName Description 'GÖKVATAN uçuş operasyon ve emniyet sistemi merkezi sunucusu'
Invoke-Nssm set $ServiceName Start SERVICE_AUTO_START
Invoke-Nssm set $ServiceName ObjectName 'NT AUTHORITY\LocalService'
Invoke-Nssm set $ServiceName AppStdout (Join-Path $DataDir 'logs\sunucu.log')
Invoke-Nssm set $ServiceName AppStderr (Join-Path $DataDir 'logs\sunucu.log')
Invoke-Nssm set $ServiceName AppRotateFiles 1
# Çevrimiçi döndürme kapalı: NSSM'nin boru iş parçacığı hizmet durdurulurken askıda kalabiliyor (CI'da görüldü).
# Günlük, hizmet her başladığında 10 MB'ı aşmışsa döndürülür.
Invoke-Nssm set $ServiceName AppRotateOnline 0
Invoke-Nssm set $ServiceName AppRotateBytes 10485760
Invoke-Nssm set $ServiceName AppExit Default Restart
Invoke-Nssm set $ServiceName AppRestartDelay 5000

if (-not (Get-NetFirewallRule -DisplayName 'GOKVATAN sunucusu' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName 'GOKVATAN sunucusu' -Direction Inbound -Protocol TCP -LocalPort $Port `
        -Action Allow -Profile Domain, Private | Out-Null
}

if ($Start) {
    Start-Service $ServiceName
    Start-Sleep -Seconds 4
    & (Join-Path $InstallDir 'gokvatan-sunucu.cmd') --healthcheck
}

Write-Host ''
Write-Host "Kurulum tamamlandı. Hizmet: $ServiceName ($((Get-Service $ServiceName).Status))"
Write-Host 'Sıradaki adımlar (yönetici komut isteminde):'
Write-Host "  `"$InstallDir\gokvatan-sunucu.cmd`" --add-station OPS-01"
Write-Host "  `"$InstallDir\gokvatan-sunucu.cmd`" --create-admin 1001 --name `"Ad Soyad`""
Write-Host "  Start-Service $ServiceName"
