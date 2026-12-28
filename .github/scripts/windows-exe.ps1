<#
  Otomatik test: GOKVATAN-Kurulum-<sürüm>.exe kurulum programını gerçek bir Windows makinesinde dener.
    1. Sessiz kurulum, internetsiz (vekil sunucu ulaşılamaz adrese yönlendirilir, PATH'te Python yok)
    2. Aynı exe yeniden: program güncel, Python çalışma ortamına dokunulmaz
    3. Aynı exe /SUNUCU ile: istasyon merkezi sunucuya bağlanır, otomatik güncelleme görevi kurulur
    4. Yeni sürümün exe'si parametresiz: yalnızca değişen dosyalar, sunucu ayarı ve görev korunur
    5. Ayarlar > Uygulamalar'daki kaldırma komutu: Python dahil her şey silinir
  Parametreler: -Exe <sürüm exe'si> -Exe2 <bir sonraki deneme sürümünün exe'si> -Python <depo Python'u>
#>
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [Parameter(Mandatory = $true)][string]$Exe2,
    [Parameter(Mandatory = $true)][string]$Python
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { Write-Verbose 'konsol yok' }

function Check([bool]$Condition, [string]$Message) {
    if (-not $Condition) { Write-Host "HATA: $Message"; exit 1 }
    Write-Host "tamam: $Message"
}
function Get-Digest([string[]]$Output) {
    $m = $Output | Select-String -Pattern '[0-9a-f]{64}' | Select-Object -First 1
    if (-not $m) { return '' }
    return $m.Matches[0].Value
}

$src = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$version = ([regex]::Match((Get-Content "$src\gokvatan\__init__.py" -Raw), '__version__ = "([^"]+)"')).Groups[1].Value
$inst = Join-Path $env:ProgramFiles 'GOKVATAN'
$vpy = Join-Path $inst 'venv\Scripts\python.exe'
$launcher = Join-Path $inst 'baslat.pyw'
$installLog = Join-Path $env:ProgramData 'GOKVATAN\kurulum-gunlugu.txt'
$cfgFile = Join-Path $env:ProgramData 'GOKVATAN\station.json'
$uninstKey = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GOKVATAN'
$taskName = 'GOKVATAN Güncelleme'
$logs = Join-Path $env:RUNNER_TEMP 'exe-gunlukleri'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
Check (-not (Test-Path $inst)) 'başlangıçta kurulum yok'

# İnternetsiz: vekil sunucu ulaşılamaz adreste; paket deposu adresi geçersiz; PATH'te başka Python yok.
$env:HTTP_PROXY = 'http://127.0.0.1:9'
$env:HTTPS_PROXY = 'http://127.0.0.1:9'
$env:PIP_INDEX_URL = 'http://127.0.0.1:9/simple'
$env:PATH = (($env:PATH -split ';') | Where-Object { $_ -and -not (Test-Path (Join-Path $_ 'python.exe')) }) -join ';'
Check ($null -eq (Get-Command python.exe -ErrorAction SilentlyContinue)) "kurulum sırasında PATH'te Python yok"

$script:run = 0
function Invoke-Setup([string]$File, [string[]]$Extra = @()) {
    $script:run++
    $log = Join-Path $logs "setup-$($script:run).log"
    $argList = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$log`"") + $Extra
    $t = [Diagnostics.Stopwatch]::StartNew()
    $p = Start-Process -FilePath $File -ArgumentList $argList -Wait -PassThru
    $t.Stop()
    $text = if (Test-Path $log) { Get-Content $log -Raw -Encoding UTF8 } else { '' }
    $out = if (Test-Path $installLog) { Get-Content $installLog -Raw -Encoding UTF8 } else { '' }
    Copy-Item $installLog (Join-Path $logs "kurulum-gunlugu-$($script:run).txt") -ErrorAction SilentlyContinue
    if ($p.ExitCode -ne 0) {
        Write-Host '--- kurulum programı günlüğü'; Write-Host $text
        Write-Host '--- kurulum betiği çıktısı'; Write-Host $out
    }
    Write-Host ("    süre {0:N1} sn" -f $t.Elapsed.TotalSeconds)
    return [pscustomobject]@{ Code = $p.ExitCode; Log = $text; Out = $out; Seconds = $t.Elapsed.TotalSeconds }
}
function Result-Line([string]$Out) {
    $m = $Out -split "`r?`n" | Where-Object { $_ -match '^SONUÇ:' } | Select-Object -First 1
    if ($m) { return [string]$m } else { return '' }
}

$exeMb = [math]::Round((Get-Item $Exe).Length / 1MB, 1)
Write-Host "Kurulum programı: $Exe ($exeMb MB)"

# ------------------------------------------------------------------ 1. ilk kurulum
Write-Host '== 1. Sessiz kurulum (internetsiz)'
$r = Invoke-Setup $Exe @('/MASAUSTU=1')
Check ($r.Code -eq 0) "kurulum programı başarıyla bitti (çıkış kodu $($r.Code))"
Check ($r.Log -match 'Python çalışma ortamı kurulacak: Evet') 'Python çalışma ortamı kuruldu'
Check ((Result-Line $r.Out) -match "$([regex]::Escape($version)) kuruldu") "program kuruldu ($(Result-Line $r.Out))"
$pointer = Get-Content "$inst\guncel.json" -Raw | ConvertFrom-Json
Check ($pointer.surum -eq $version) "etkin sürüm $version"
Check (Test-Path "$inst\python\python.exe") 'Python kurulum klasöründe (python\python.exe)'
Check (Test-Path "$inst\python\DLLs\_tkinter.pyd") 'Tkinter Python ile birlikte kuruldu'
$venvHome = ((Get-Content "$inst\venv\pyvenv.cfg" | Where-Object { $_ -match '^\s*home\s*=' }) -split '=', 2)[1].Trim()
Check ($venvHome -eq "$inst\python") "sanal ortam paketteki Python'a dayanıyor ($venvHome)"
$probe = & $vpy -E -s -c "import tkinter, PIL, reportlab, sys; print(tkinter.TkVersion, PIL.__version__, reportlab.Version, sys.version.split()[0])"
Check ($LASTEXITCODE -eq 0 -and $probe) "Tkinter, Pillow, ReportLab yüklü ($probe)"
Push-Location $inst
$out = & $vpy -E -s $launcher --client-digest
Pop-Location
$installed = Get-Digest $out
$fromRepo = Get-Digest (& $Python "$src\main.py" --client-digest)
Check ($installed -ne '' -and $installed -eq $fromRepo) "kurulan programın özeti depodakiyle aynı ($installed)"
$reg = Get-ItemProperty $uninstKey
Check ($reg.DisplayVersion -eq $version -and $reg.InstallLocation -eq $inst) "Ayarlar > Uygulamalar kaydı ($($reg.DisplayName) $($reg.DisplayVersion))"
Check ($reg.Publisher -eq 'Quinta Software Inc.') "Uygulamalar listesinde yayıncı ($($reg.Publisher))"
Check ($reg.EstimatedSize -gt 30000) "kayıttaki boyut Python dahil ($([math]::Round($reg.EstimatedSize / 1024)) MB)"
$shell = New-Object -ComObject WScript.Shell
foreach ($lnk in @((Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\GOKVATAN.lnk'), (Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk'))) {
    Check (Test-Path $lnk) "kısayol: $lnk"
    $sc = $shell.CreateShortcut($lnk)
    Check ($sc.TargetPath -eq "$inst\venv\Scripts\pythonw.exe" -and $sc.Arguments -like "*$launcher*") 'kısayol paketteki Python ile başlatıcıyı açıyor'
}
Check ($null -eq (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) 'bağımsız istasyonda güncelleme görevi yok'
foreach ($rule in (Get-Acl "$inst\python\python.exe").Access) {
    $sid = $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
    if (@('S-1-5-32-544', 'S-1-5-18') -contains $sid) { continue }
    Check (-not ($rule.FileSystemRights.ToString() -match 'Write|Modify|FullControl|Delete')) "python.exe: $($rule.IdentityReference) yalnızca okur"
}
$pyStamp = (Get-Item "$inst\python\python312.dll" -ErrorAction SilentlyContinue)
if (-not $pyStamp) { $pyStamp = Get-ChildItem "$inst\python" -Filter 'python3*.dll' | Where-Object { $_.Name -ne 'python3.dll' } | Select-Object -First 1 }
$pyTime = $pyStamp.LastWriteTimeUtc
$sizeMb = [math]::Round(((Get-ChildItem $inst -Recurse -File -Force | Measure-Object Length -Sum).Sum) / 1MB, 1)
Write-Host "    kurulum klasörü: $sizeMb MB (Python, sanal ortam ve program)"
$regMb = [math]::Round((Get-ItemProperty $uninstKey).EstimatedSize / 1024, 1)
Check ([math]::Abs($regMb - $sizeMb) -lt 0.15 * $sizeMb) "Uygulamalar listesindeki boyut ($regMb MB) kurulum klasörüne yakın ($sizeMb MB)"
$firstSeconds = $r.Seconds

# ------------------------------------------------------------------ 2. aynı exe yeniden
Write-Host '== 2. Aynı kurulum programı yeniden'
$r = Invoke-Setup $Exe
Check ($r.Code -eq 0) 'yeniden çalıştırma başarılı'
Check ($r.Log -match 'Python çalışma ortamı kurulacak: Hayır') 'Python çalışma ortamına dokunulmadı'
Check ((Get-Item $pyStamp.FullName).LastWriteTimeUtc -eq $pyTime) "Python dosyaları değişmedi ($($pyStamp.Name))"
Check ((Result-Line $r.Out) -match 'güncel') "program güncel, dosya kopyalanmadı ($(Result-Line $r.Out))"
Check (Test-Path (Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk')) 'masaüstü kısayolu korundu'

# ------------------------------------------------------------------ 3. merkezi sunucuya bağlama
Write-Host '== 3. Aynı kurulum programı merkezi sunucu parametreleriyle'
$key = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 43 | ForEach-Object { [char]$_ })
$keyFile = Join-Path $env:RUNNER_TEMP 'istasyon.anahtar'
[IO.File]::WriteAllText($keyFile, $key)
$r = Invoke-Setup $Exe @('/SUNUCU=http://127.0.0.1:18790', "/ANAHTARDOSYASI=`"$keyFile`"", '/OTOMATIKGUNCELLEME=1')
Remove-Item $keyFile
Check ($r.Code -eq 0) 'sunucuya bağlama başarılı'
Check (-not ($r.Log -match [regex]::Escape($key)) -and -not ($r.Out -match [regex]::Escape($key))) 'anahtar kurulum günlüklerinde yok'
$cfg = Get-Content $cfgFile -Raw | ConvertFrom-Json
Check ($cfg.mode -eq 'server' -and $cfg.url -eq 'http://127.0.0.1:18790' -and $cfg.key -eq $key) 'bilgisayar geneli istasyon ayarı yazıldı'
Check ($null -ne (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) 'otomatik güncelleme görevi kuruldu'

# ------------------------------------------------------------------ 4. yeni sürümün exe'si
Write-Host '== 4. Yeni sürümün kurulum programı (parametresiz)'
$next = ([regex]::Match((Get-Item $Exe2).Name, 'Kurulum-(.+)\.exe$')).Groups[1].Value
$r = Invoke-Setup $Exe2
Check ($r.Code -eq 0) "güncelleme başarılı ($version -> $next)"
Check ($r.Log -match 'Python çalışma ortamı kurulacak: Hayır') 'Python çalışma ortamına dokunulmadı'
$line = Result-Line $r.Out
Check ($line -match "$([regex]::Escape($version)) -> $([regex]::Escape($next))" -and $line -match 'alınan 2 dosya') "yalnızca değişen 2 dosya alındı ($line)"
Check ((Get-Content "$inst\guncel.json" -Raw | ConvertFrom-Json).surum -eq $next) "etkin sürüm $next"
$links = & $vpy -E -s -c "import os,sys; a,b=sys.argv[1:3]; s1,s2=os.stat(a+r'\main.py'),os.stat(b+r'\main.py'); print(s1.st_ino==s2.st_ino and s1.st_nlink>=2)" "$inst\surumler\$version" "$inst\surumler\$next"
Check ($links -eq 'True') 'değişmeyen dosyalar diskte bir kez (NTFS sabit bağlantı)'
$cfg2 = Get-Content $cfgFile -Raw | ConvertFrom-Json
Check ($cfg2.mode -eq 'server' -and $cfg2.key -eq $key) 'sunucu ayarı korundu'
Check ($null -ne (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) 'otomatik güncelleme görevi korundu'
Check ((Get-ItemProperty $uninstKey).DisplayVersion -eq $next) 'Uygulamalar listesinde yeni sürüm'

# ------------------------------------------------------------------ 5. eski sürümün exe'si (geri dönüş onayı)
Write-Host '== 5. Eski sürümün kurulum programı'
$r = Invoke-Setup $Exe
Check ($r.Code -ne 0) "daha yeni sürüm kuruluyken eski exe onaysız ilerlemedi (çıkış kodu $($r.Code))"
Check ((Get-Content "$inst\guncel.json" -Raw | ConvertFrom-Json).surum -eq $next) "etkin sürüm değişmedi ($next)"

# ------------------------------------------------------------------ 6. kaldırma
Write-Host '== 6. Kaldırma (Ayarlar > Uygulamalar komutu)'
$quiet = (Get-ItemProperty $uninstKey).QuietUninstallString
$p = Start-Process -FilePath cmd.exe -ArgumentList "/S /C `"$quiet`"" -Wait -PassThru -NoNewWindow
Check ($p.ExitCode -eq 0) "kaldırma komutu başarılı ($quiet)"
Check (-not (Test-Path $inst)) 'kurulum klasörü (Python dahil) silindi'
Check (-not (Test-Path $uninstKey)) 'Uygulamalar listesinden çıkarıldı'
Check ($null -eq (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) 'güncelleme görevi kaldırıldı'
Check (-not (Test-Path (Join-Path $env:PUBLIC 'Desktop\GOKVATAN.lnk'))) 'masaüstü kısayolu kaldırıldı'

Write-Host ''
Write-Host "Özet: exe $exeMb MB; ilk kurulum $([math]::Round($firstSeconds)) sn; kurulu boyut $sizeMb MB"
