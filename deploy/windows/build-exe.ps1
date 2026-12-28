<#
.SYNOPSIS
    GÖKVATAN Windows kurulum programını (GOKVATAN-Kurulum-<sürüm>.exe) üretir.

.DESCRIPTION
    1. exe_hazirla.py ile içeriği hazırlar: bu betiği çalıştıran Python'un çalışma ortamı (Tkinter dahil), program
       dosyaları, bağımlılık paketleri (.whl) ve kurulum penceresi görselleri.
    2. Inno Setup derleyicisinin sabit sürümünü NuGet'teki Tools.InnoSetup paketinden indirir ve özetini denetler
       (kurulum gerektirmez; -Iscc ile başka bir ISCC.exe verilebilir).
    3. deploy\windows\gokvatan.iss betiğini derler: dist\GOKVATAN-Kurulum-<sürüm>.exe

    Pakete konacak Python 64 bit, Tkinter'li ve 3.11 veya üstü olmalıdır (python.org kurulumu ya da
    actions/setup-python). Gerekirse -Python ile verilir.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File deploy\windows\build-exe.ps1
    powershell -ExecutionPolicy Bypass -File deploy\windows\build-exe.ps1 -Python C:\Python312\python.exe -Out C:\cikti
#>
[CmdletBinding()]
param(
    [string]$Python = '',
    [string]$Out = '',
    [string]$Work = '',
    [string]$Iscc = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }

# Derleyici sürümü sabittir: aynı kaynaktan aynı kurulum programı çıkar.
$InnoVersion = '6.7.3'
$InnoSha256 = 'F780898E402FF80612CC8D9FCB8C6E02932BD1CB4C900FFDAA31F9341CFB49F4'

function Fail([string]$Message) {
    Write-Host "HATA: $Message" -ForegroundColor Red
    exit 1
}

$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Out) { $Out = Join-Path $Repo 'dist' }
if (-not $Work) { $Work = Join-Path $Repo 'build\exe' }
New-Item -ItemType Directory -Force -Path $Out, $Work | Out-Null

# --- Python
if (-not $Python) {
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $cmd) { Fail 'Python bulunamadı; -Python ile python.exe yolunu verin.' }
    $Python = $cmd.Source
}
$info = & $Python -c "import sys, struct, tkinter; print(sys.version_info >= (3, 11) and struct.calcsize('P') == 8); print('%d.%d.%d' % sys.version_info[:3]); print(sys.base_prefix)"
if ($LASTEXITCODE -ne 0 -or $info[0] -ne 'True') { Fail "Python 3.11+ (64 bit, Tkinter'li) gerekli: $Python" }
Write-Host "Python  : $($info[1]) ($($info[2]))"

# --- içerik
$Payload = Join-Path $Work 'payload'
& $Python -m pip install --quiet --disable-pip-version-check pillow
if ($LASTEXITCODE -ne 0) { Fail 'pillow kurulamadı (görseller için).' }
& $Python (Join-Path $PSScriptRoot 'exe_hazirla.py') --cikti $Payload
if ($LASTEXITCODE -ne 0) { Fail 'Kurulum içeriği hazırlanamadı.' }
$Version = (Get-Content (Join-Path $Payload 'surum.txt') -Raw).Trim()
$PyMark = (Get-Content (Join-Path $Payload 'python\GOKVATAN-PYTHON.txt') -Raw).Trim()

# --- Inno Setup derleyicisi
# -Iscc verilmedikçe bilgisayarda kurulu Inno Setup kullanılmaz: aynı kaynaktan aynı kurulum programı çıksın diye
# sabit sürüm (özeti denetlenmiş NuGet paketi) çalışma klasörüne açılır.
if (-not $Iscc) {
    $pinned = Join-Path $Work "inno-$InnoVersion\tools\ISCC.exe"
    if (Test-Path $pinned) { $Iscc = $pinned }
}
if (-not $Iscc) {
    $nupkg = Join-Path $Work "tools.innosetup.$InnoVersion.nupkg"
    $url = "https://api.nuget.org/v3-flatcontainer/tools.innosetup/$InnoVersion/tools.innosetup.$InnoVersion.nupkg"
    Write-Host "Inno Setup $InnoVersion indiriliyor..."
    Invoke-WebRequest -Uri $url -OutFile $nupkg -UseBasicParsing
    $sum = (Get-FileHash -Algorithm SHA256 $nupkg).Hash
    if ($sum -ne $InnoSha256) { Fail "Inno Setup paketinin özeti beklenenden farklı: $sum" }
    $dir = Join-Path $Work "inno-$InnoVersion"
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($nupkg, $dir)
    $Iscc = Join-Path $dir 'tools\ISCC.exe'
}
if (-not (Test-Path $Iscc)) { Fail "ISCC.exe bulunamadı: $Iscc" }
Write-Host "Derleyici: $Iscc"

# --- derleme
& $Iscc /Q "/DAppVersion=$Version" "/DPayload=$Payload" "/DPythonSurum=$PyMark" "/DOutDir=$Out" `
    (Join-Path $PSScriptRoot 'gokvatan.iss')
if ($LASTEXITCODE -ne 0) { Fail "Inno Setup derlemesi başarısız (çıkış kodu $LASTEXITCODE)." }
$Exe = Join-Path $Out "GOKVATAN-Kurulum-$Version.exe"
if (-not (Test-Path $Exe)) { Fail "Kurulum programı oluşmadı: $Exe" }
$mb = [math]::Round((Get-Item $Exe).Length / 1MB, 1)
$sha = (Get-FileHash -Algorithm SHA256 $Exe).Hash.ToLower()
"$sha  GOKVATAN-Kurulum-$Version.exe" | Set-Content -Encoding ascii "$Exe.sha256"
Write-Host "Kurulum programı: $Exe ($mb MB)"
Write-Host "SHA-256: $sha"
