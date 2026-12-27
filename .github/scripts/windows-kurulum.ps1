<#
  Otomatik test: Windows istasyon ve sunucu (NSSM hizmeti) kurulum betiklerini gerçek bir Windows makinesinde dener.
  Yönetici olarak çalışır (GitHub Actions Windows makineleri yöneticidir). Parametre: -Nssm <nssm.exe yolu>.
#>
param(
    [Parameter(Mandatory = $true)][string]$Nssm,
    [string]$DigestFile = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { Write-Verbose 'konsol yok' }

function Check([bool]$Condition, [string]$Message) {
    if (-not $Condition) { Write-Host "HATA: $Message"; exit 1 }
    Write-Host "tamam: $Message"
}
function Invoke-Script([string]$File, [string[]]$Arguments) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $File @Arguments
    if ($LASTEXITCODE -ne 0) { Write-Host "HATA: $File çıkış kodu $LASTEXITCODE"; exit 1 }
}
function Get-Digest([string[]]$Output) {
    $m = $Output | Select-String -Pattern '[0-9a-f]{64}' | Select-Object -First 1
    if (-not $m) { return '' }
    return $m.Matches[0].Value
}

$src = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$py = (Get-Command python).Source
$adminSids = @('S-1-5-32-544', 'S-1-5-18')

# ------------------------------------------------------------------ istasyon
Write-Host '== İstasyon kurulumu'
$key = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 43 | ForEach-Object { [char]$_ })
& powershell -NoProfile -ExecutionPolicy Bypass -File "$src\deploy\windows\install-client.ps1" -Python $py -Server 'http://127.0.0.1:18790' -Key $key
if ($LASTEXITCODE -ne 0) {
    Write-Host '--- teşhis'
    whoami /groups /fo list | Select-String -Pattern 'Group Name|Attributes|Mandatory Label'
    $vp = Join-Path $env:ProgramFiles 'GOKVATAN\venv\Scripts\python.exe'
    icacls (Join-Path $env:ProgramFiles 'GOKVATAN')
    icacls (Join-Path $env:ProgramFiles 'GOKVATAN\venv')
    icacls $vp
    Get-Content (Join-Path $env:ProgramFiles 'GOKVATAN\venv\pyvenv.cfg')
    icacls (Split-Path $py -Parent)
    try { & $vp -c 'print(42)' } catch { Write-Host "powershell: $_" }
    cmd /c "`"$vp`" -c print(43) & echo cmd cikis %ERRORLEVEL%"
    Write-Host 'HATA: istasyon kurulumu başarısız'
    exit 1
}
$inst = Join-Path $env:ProgramFiles 'GOKVATAN'
$app = Join-Path $inst 'app'
Check (Test-Path "$app\main.py") 'program kuruldu'
Check (-not (Test-Path "$app\cockpit_ai\server")) 'istasyonda sunucu kodu yok'
$cfgFile = Join-Path $env:ProgramData 'GOKVATAN\station.json'
$cfg = Get-Content $cfgFile -Raw | ConvertFrom-Json
Check ($cfg.mode -eq 'server' -and $cfg.url -eq 'http://127.0.0.1:18790' -and $cfg.key -eq $key) 'bilgisayar geneli istasyon ayarı'
Check (Test-Path (Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\GOKVATAN.lnk')) 'Başlat menüsü kısayolu'
Check (Test-Path (Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk')) 'ortak masaüstü kısayolu'
foreach ($p in @($inst, $app, "$app\main.py", $cfgFile)) {
    foreach ($rule in (Get-Acl $p).Access) {
        $sid = $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
        if ($adminSids -contains $sid) { continue }
        $rights = $rule.FileSystemRights.ToString()
        Check (-not ($rights -match 'Write|Modify|FullControl|Delete|ChangePermissions|TakeOwnership')) `
            "$p : $($rule.IdentityReference) yalnızca okur ($rights)"
    }
}
foreach ($p in @("$app\main.py", $cfgFile, (Join-Path $inst 'venv\Scripts\python.exe'), (Join-Path $inst 'venv\pyvenv.cfg'))) {
    $read = @((Get-Acl $p).Access | Where-Object {
        $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value -eq 'S-1-5-32-545' -and
        $_.AccessControlType -eq 'Allow' -and $_.FileSystemRights.ToString() -match 'ReadAndExecute' })
    Check ($read.Count -gt 0) "$p : personel okuyup çalıştırabiliyor"
}
$vpy = Join-Path $inst 'venv\Scripts\python.exe'
$out = & $vpy -E -s "$app\main.py" --client-digest
$out | ForEach-Object { Write-Host $_ }
$installed = Get-Digest $out
$fromRepo = Get-Digest (& $py "$src\main.py" --client-digest)
Check ($installed -ne '' -and $installed -eq $fromRepo) "kurulan programın özeti depodakiyle aynı ($installed)"
if ($DigestFile) { [IO.File]::WriteAllText($DigestFile, $installed) }
$probe = & $vpy -E -s -c "import sys; sys.path.insert(0, r'$app'); from cockpit_ai.store import load_station_config as l; c = l(); print(c['mode'], c['managed'])"
Check ($probe -eq 'server True') 'program bilgisayar geneli ayarı yönetilen ayar olarak okuyor'

# ------------------------------------------------------------------ sunucu
Write-Host '== Sunucu kurulumu (NSSM hizmeti)'
Invoke-Script "$src\deploy\windows\install-server.ps1" @('-Nssm', $Nssm, '-Python', $py, '-Port', '18790')
$sinst = Join-Path $env:ProgramFiles 'GOKVATAN-Sunucu'
$data = Join-Path $env:ProgramData 'GOKVATAN-Sunucu'
$cmd = Join-Path $sinst 'gokvatan-sunucu.cmd'
Check (Test-Path (Join-Path $sinst 'nssm.exe')) 'nssm.exe kurulum klasörüne kopyalandı'
$svc = Get-CimInstance Win32_Service -Filter "Name='GOKVATAN-Sunucu'"
Check ($null -ne $svc) 'hizmet tanımlandı'
Check ($svc.StartName -match 'LocalService') "hizmet hesabı LOCAL SERVICE ($($svc.StartName))"
Check ($svc.PathName -like "*$sinst\nssm.exe*") "hizmet kurulum klasöründeki nssm.exe'yi çalıştırıyor ($($svc.PathName))"
Check ($svc.StartMode -eq 'Auto') 'hizmet otomatik başlıyor'
foreach ($p in @("$sinst\venv\Scripts\python.exe", "$sinst\app\gokvatan_server.py", "$data\sunucu.env")) {
    $svcRead = @((Get-Acl $p).Access | Where-Object {
        $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value -eq 'S-1-5-19' -and $_.AccessControlType -eq 'Allow' })
    Check ($svcRead.Count -gt 0) "$p : hizmet hesabı okuyabiliyor"
}
foreach ($rule in (Get-Acl "$data\sunucu.env").Access) {
    $sid = $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
    Check ($adminSids -contains $sid -or $sid -eq 'S-1-5-19') "sunucu.env yalnızca yönetici / SYSTEM / LOCAL SERVICE ($($rule.IdentityReference))"
}

$added = & $cmd --add-station OPS-01
$m = $added | Select-String -Pattern 'Anahtar\s*:\s*(\S+)' | Select-Object -First 1
Check ($null -ne $m) 'istasyon tanımlandı'
$stationKey = $m.Matches[0].Groups[1].Value
'740318' | & $cmd --create-admin 1001 --name 'Deneme Yonetici' --pin-stdin
Check ($LASTEXITCODE -eq 0) 'ilk yönetici tanımlandı'

Start-Service 'GOKVATAN-Sunucu'
$healthy = $false
for ($i = 0; $i -lt 30; $i++) {
    & $cmd --healthcheck | Out-Null
    if ($LASTEXITCODE -eq 0) { $healthy = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $healthy) { Get-Content "$data\logs\sunucu.log" -Tail 60 -ErrorAction SilentlyContinue }
Check $healthy 'hizmet çalışıyor ve sağlıklı'

$env:GV_URL = 'http://127.0.0.1:18790'
$env:GV_KEY = $stationKey
$env:GV_STAFF = '1001'
$env:GV_PIN = '740318'
& $py "$src\.github\scripts\login_check.py"
Check ($LASTEXITCODE -eq 0) 'istasyondan sunucuya oturum açıldı, zincirler bütün'
& $cmd --status

Write-Host '== Hizmeti durdurma'
Write-Host "NSSM sürümü: $((Get-Item (Join-Path $sinst 'nssm.exe')).VersionInfo.FileVersion)"
$t0 = Get-Date
$s = Get-Service 'GOKVATAN-Sunucu'
$s.Stop()
$graceful = $true
try {
    $s.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(25))
    Write-Host ("hizmet {0:N1} sn'de durdu" -f ((Get-Date) - $t0).TotalSeconds)
} catch {
    $graceful = $false
    Write-Host '--- teşhis: hizmet 25 sn içinde durmadı'
    Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python|nssm|conhost' } |
        Format-Table ProcessId, ParentProcessId, Name, CommandLine -AutoSize | Out-String -Width 400 | Write-Host
    Get-WinEvent -FilterHashtable @{ LogName = 'Application'; ProviderName = 'nssm' } -MaxEvents 20 -ErrorAction SilentlyContinue |
        ForEach-Object { Write-Host "$($_.TimeCreated) $($_.Message)" }
}
Get-Content "$data\logs\sunucu.log" -Tail 25 -Encoding UTF8 -ErrorAction SilentlyContinue
if (-not $graceful) {
    $procId = (Get-CimInstance Win32_Service -Filter "Name='GOKVATAN-Sunucu'").ProcessId
    if ($procId) { & taskkill /PID $procId /T /F }
    Check $false 'hizmet düzgün durdu'
}
Check ($s.Status -eq 'Stopped') 'hizmet düzgün durdu'
& $cmd --status | Select-String -Pattern 'Denetim'
Start-Service 'GOKVATAN-Sunucu'

# ------------------------------------------------------------------ kaldırma
Write-Host '== Kaldırma'
Invoke-Script "$src\deploy\windows\install-client.ps1" @('-Uninstall')
Check (-not (Test-Path $inst)) 'istasyon kaldırıldı'
& $cmd --healthcheck | Out-Null
Check ($LASTEXITCODE -eq 0) 'sunucu, istasyon kaldırıldıktan sonra da çalışıyor'
Invoke-Script "$src\deploy\windows\install-server.ps1" @('-Uninstall')
Check ($null -eq (Get-Service 'GOKVATAN-Sunucu' -ErrorAction SilentlyContinue)) 'hizmet kaldırıldı'
Check (-not (Test-Path $sinst)) 'sunucu programı kaldırıldı'
Check (Test-Path "$data\sunucu.env") 'veri klasörü korundu'
Write-Host 'Windows kurulum denetimi tamamlandı.'
