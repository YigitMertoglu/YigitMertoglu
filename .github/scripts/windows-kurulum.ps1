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
& powershell -NoProfile -ExecutionPolicy Bypass -File "$src\deploy\windows\install-client.ps1" -Python $py -Server 'http://127.0.0.1:18790' -Key $key -AutoUpdate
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
$vpy = Join-Path $inst 'venv\Scripts\python.exe'
$launcher = Join-Path $inst 'baslat.pyw'
$version = ([regex]::Match((Get-Content "$src\gokvatan\__init__.py" -Raw), '__version__ = "([^"]+)"')).Groups[1].Value
$pointer = Get-Content "$inst\guncel.json" -Raw | ConvertFrom-Json
$app = Join-Path $inst $pointer.klasor
Check ($pointer.surum -eq $version -and $pointer.klasor -eq "surumler/$version") "etkin sürüm $version (surumler\$version)"
Check (Test-Path "$app\main.py") 'program sürüm klasörüne kuruldu'
Check (Test-Path "$app\manifest.json") 'sürüm klasöründe dosya listesi (manifest.json)'
Check (-not (Test-Path "$app\cockpit_ai\server")) 'istasyonda sunucu kodu yok'
Check (-not (Test-Path "$inst\app")) 'eski tek klasörlü yerleşim (app) yok'
Check (Test-Path "$inst\kaldir.ps1") 'kaldırma betiği kurulum klasöründe'
$cfgFile = Join-Path $env:ProgramData 'GOKVATAN\station.json'
$cfg = Get-Content $cfgFile -Raw | ConvertFrom-Json
Check ($cfg.mode -eq 'server' -and $cfg.url -eq 'http://127.0.0.1:18790' -and $cfg.key -eq $key) 'bilgisayar geneli istasyon ayarı'
$shell = New-Object -ComObject WScript.Shell
foreach ($lnk in @((Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\GOKVATAN.lnk'), (Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk'))) {
    Check (Test-Path $lnk) "kısayol: $lnk"
    $sc = $shell.CreateShortcut($lnk)
    Check ($sc.TargetPath -like '*\venv\Scripts\pythonw.exe' -and $sc.Arguments -like "*$launcher*" -and $sc.WorkingDirectory -eq $inst) `
        "kısayol başlatıcıyı açıyor ($($sc.TargetPath) $($sc.Arguments))"
}
foreach ($p in @($inst, "$inst\surumler", $app, "$app\main.py", $launcher, "$inst\guncel.json", $cfgFile)) {
    foreach ($rule in (Get-Acl $p).Access) {
        $sid = $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
        if ($adminSids -contains $sid) { continue }
        $rights = $rule.FileSystemRights.ToString()
        Check (-not ($rights -match 'Write|Modify|FullControl|Delete|ChangePermissions|TakeOwnership')) `
            "$p : $($rule.IdentityReference) yalnızca okur ($rights)"
    }
}
foreach ($p in @("$app\main.py", $launcher, "$inst\guncel.json", $cfgFile, $vpy, (Join-Path $inst 'venv\pyvenv.cfg'))) {
    $read = @((Get-Acl $p).Access | Where-Object {
        $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value -eq 'S-1-5-32-545' -and
        $_.AccessControlType -eq 'Allow' -and $_.FileSystemRights.ToString() -match 'ReadAndExecute' })
    Check ($read.Count -gt 0) "$p : personel okuyup çalıştırabiliyor"
}

# Ayarlar > Uygulamalar kaydı ve otomatik güncelleme görevi
$reg = Get-ItemProperty 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GOKVATAN'
Check ($reg.DisplayName -eq 'GÖKVATAN' -and $reg.DisplayVersion -eq $version) "Uygulamalar listesinde GÖKVATAN $($reg.DisplayVersion)"
Check ($reg.UninstallString -like "*$inst\kaldir.ps1*-Uninstall*" -and $reg.EstimatedSize -gt 1000) "Kaldır komutu ve boyut ($($reg.EstimatedSize) KB)"
$task = Get-ScheduledTask -TaskName 'GOKVATAN Güncelleme'
Check ($task.Principal.UserId -match 'SYSTEM|S-1-5-18') "güncelleme görevi SYSTEM hesabıyla ($($task.Principal.UserId))"
Check ($task.Actions[0].Execute -eq $vpy -and $task.Actions[0].Arguments -like '*--kurulum guncelle --sunucu*') 'güncelleme görevi sunucudan güncelliyor'
Check ($task.Triggers.Count -eq 2) 'güncelleme görevi açılışta ve her gün'

Push-Location $inst
$out = & $vpy -E -s $launcher --client-digest
Pop-Location
$out | ForEach-Object { Write-Host $_ }
$installed = Get-Digest $out
$fromRepo = Get-Digest (& $py "$src\main.py" --client-digest)
Check ($installed -ne '' -and $installed -eq $fromRepo) "kurulan programın özeti depodakiyle aynı ($installed)"
if ($DigestFile) { [IO.File]::WriteAllText($DigestFile, $installed) }
$probe = & $vpy -E -s -c "import sys; sys.path.insert(0, r'$app'); from cockpit_ai.store import load_station_config as l; c = l(); print(c['mode'], c['managed'])"
Check ($probe -eq 'server True') 'program bilgisayar geneli ayarı yönetilen ayar olarak okuyor'

# ------------------------------------------------------------------ fark güncellemesi
Write-Host '== Fark güncellemesi (yalnızca değişen dosyalar)'
$parts = $version.Split('.')
$next = "$($parts[0]).$($parts[1]).$([int]$parts[2] + 1)"
$src2 = Join-Path $env:RUNNER_TEMP 'gokvatan-yeni'
if (Test-Path $src2) { Remove-Item -Recurse -Force $src2 }
New-Item -ItemType Directory -Path $src2 | Out-Null
foreach ($f in @('main.py', 'admin_app.py', 'cockpit_bridge.py', 'requirements.txt')) { Copy-Item "$src\$f" $src2 }
foreach ($d in @('gokvatan', 'cockpit_ai', 'avionics', 'deploy')) { Copy-Item -Recurse "$src\$d" $src2 }
$init = "$src2\gokvatan\__init__.py"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[IO.File]::WriteAllText($init, ((Get-Content $init -Raw -Encoding UTF8) -replace '__version__ = "[^"]+"', "__version__ = `"$next`""), $utf8NoBom)
Add-Content -Path "$src2\avionics\fuel.py" -Value '# deneme yaması' -Encoding UTF8
$upd = & powershell -NoProfile -ExecutionPolicy Bypass -File "$src2\deploy\windows\install-client.ps1" -Python $py -AutoUpdate
$upd | ForEach-Object { Write-Host $_ }
Check ($LASTEXITCODE -eq 0) "yeni sürüm ($next) kuruldu"
$line = $upd | Select-String -Pattern '^SONUÇ:' | Select-Object -First 1
Check ($null -ne $line -and "$line" -match "$version -> $next" -and "$line" -match 'alınan 2 dosya') "yalnızca değişen 2 dosya alındı ($line)"
$links = & $vpy -E -s -c "import os,sys; a,b=sys.argv[1:3]; s1,s2=os.stat(a+r'\main.py'),os.stat(b+r'\main.py'); f1,f2=os.stat(a+r'\avionics\fuel.py'),os.stat(b+r'\avionics\fuel.py'); print(s1.st_ino==s2.st_ino and s1.st_nlink>=2, f1.st_ino!=f2.st_ino)" "$inst\surumler\$version" "$inst\surumler\$next"
Check ($links -eq 'True True') "değişmeyen dosya diskte bir kez (NTFS sabit bağlantı), değişen ayrı ($links)"
$cfg2 = Get-Content $cfgFile -Raw | ConvertFrom-Json
Check ($cfg2.key -eq $key) 'güncelleme istasyon ayarını korudu'
Check ((Get-ItemProperty 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GOKVATAN').DisplayVersion -eq $next) 'Uygulamalar listesinde yeni sürüm'
& $vpy -E -s $launcher --kurulum geri-al
Check ($LASTEXITCODE -eq 0 -and (Get-Content "$inst\guncel.json" -Raw | ConvertFrom-Json).surum -eq $version) "geri alma: $next -> $version"
& $vpy -E -s $launcher --kurulum durum
Remove-Item -Recurse -Force $src2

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

Write-Host '== İstasyonun sunucudan güncellenmesi'
# İstasyon, sunucuda tanımlanan anahtarla yeniden yapılandırılır (kurulum yeniden çalıştırılır: program güncel
# olduğu için dosya kopyalanmaz), sonra zamanlanmış görev elle başlatılır.
$re = & powershell -NoProfile -ExecutionPolicy Bypass -File "$src\deploy\windows\install-client.ps1" -Python $py -Server 'http://127.0.0.1:18790' -Key $stationKey -AutoUpdate
$re | Select-String -Pattern '^SONUÇ:' | ForEach-Object { Write-Host $_ }
Check ($LASTEXITCODE -eq 0 -and "$($re | Select-String -Pattern '^SONUÇ:')" -match 'güncel') 'kurulumu yeniden çalıştırmak dosya kopyalamadı (program güncel)'
$logFile = "$inst\guncelleme.jsonl"
$before = @(Get-Content $logFile -Encoding UTF8).Count
Start-ScheduledTask -TaskName 'GOKVATAN Güncelleme'
$done = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 2
    $t = Get-ScheduledTask -TaskName 'GOKVATAN Güncelleme'
    if ($t.State -ne 'Running' -and @(Get-Content $logFile -Encoding UTF8).Count -gt $before) { $done = $true; break }
}
$info = Get-ScheduledTaskInfo -TaskName 'GOKVATAN Güncelleme'
Write-Host "görev sonucu: $($info.LastTaskResult), son çalışma: $($info.LastRunTime)"
Check $done 'güncelleme görevi çalıştı ve günlüğe yazdı'
$hist = Get-Content "$inst\guncelleme.jsonl" -Encoding UTF8 | Select-Object -Last 3
$hist | ForEach-Object { Write-Host $_ }
$lastEvent = ($hist | Select-Object -Last 1) | ConvertFrom-Json
Check ($lastEvent.islem -eq 'denetim' -and $lastEvent.sonuc -eq 'guncel' -and $lastEvent.kaynak -like 'sunucu*') `
    "görev sunucudaki sürümü denetledi: istasyon güncel ($($lastEvent.islem) $($lastEvent.sonuc))"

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
# Ayarlar > Uygulamalar > Kaldır'ın çalıştırdığı komut: kurulum klasöründeki kaldir.ps1
Invoke-Script "$inst\kaldir.ps1" @('-Uninstall', '-InstallDir', $inst)
Check (-not (Test-Path $inst)) 'istasyon kaldırıldı'
Check (-not (Test-Path 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GOKVATAN')) 'Uygulamalar listesinden çıkarıldı'
Check ($null -eq (Get-ScheduledTask -TaskName 'GOKVATAN Güncelleme' -ErrorAction SilentlyContinue)) 'güncelleme görevi kaldırıldı'
Check (-not (Test-Path (Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk'))) 'masaüstü kısayolu kaldırıldı'
& $cmd --healthcheck | Out-Null
Check ($LASTEXITCODE -eq 0) 'sunucu, istasyon kaldırıldıktan sonra da çalışıyor'
Invoke-Script "$src\deploy\windows\install-server.ps1" @('-Uninstall')
Check ($null -eq (Get-Service 'GOKVATAN-Sunucu' -ErrorAction SilentlyContinue)) 'hizmet kaldırıldı'
Check (-not (Test-Path $sinst)) 'sunucu programı kaldırıldı'
Check (Test-Path "$data\sunucu.env") 'veri klasörü korundu'
Write-Host 'Windows kurulum denetimi tamamlandı.'
