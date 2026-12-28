<#
.SYNOPSIS
    GÖKVATAN kurulum sihirbazını açar (KURULUM.cmd bunu yönetici olarak çalıştırır).

.DESCRIPTION
    1. Python 3.11+ (Tkinter ile, tüm kullanıcılar için kurulmuş) aranır: py -3.13 / -3.12 / -3.11, python.
    2. Bulunamazsa ve kurulum klasöründe (veya kurulum\ altında) python-3.1x.x-amd64.exe varsa, Python tüm
       kullanıcılar için, Tcl/Tk ile ve sessizce kurulur; ardından yeniden aranır. İnternetten bir şey indirilmez.
    3. Sihirbaz pythonw -E -s kurulum.pyw ile açılır (PYTHONPATH vb. ortam değişkenleri ve kullanıcı site-packages
       yok sayılır).
#>
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

function Show-Message([string]$Text, [string]$Icon = 'Error') {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show($Text, 'GÖKVATAN Kurulum', 'OK', $Icon)
    } catch {
        Write-Host $Text
    }
}

function Find-Python {
    $profilesRoot = Split-Path $env:PUBLIC -Parent
    foreach ($candidate in @(@('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'), @('python'))) {
        $exe = $candidate[0]
        $rest = @()
        if ($candidate.Length -gt 1) { $rest = $candidate[1..($candidate.Length - 1)] }
        try {
            $out = & $exe @rest -c 'import sys, tkinter; print(sys.executable); sys.exit(sys.version_info < (3, 11))' 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $out) { continue }
            $path = ([string]($out | Select-Object -Last 1)).Trim()
            if ($path.StartsWith($profilesRoot, [StringComparison]::OrdinalIgnoreCase)) { continue }   # yalnızca bir kullanıcı için
            if ($path -match '\\WindowsApps\\') { continue }                                         # Microsoft Store kopyası
            return $path
        } catch {
            continue
        }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    $bundled = @(Get-ChildItem -Path $Root, (Join-Path $Root 'kurulum') -Filter 'python-3.1*-amd64.exe' -File -ErrorAction SilentlyContinue |
                 Sort-Object Name -Descending)
    if ($bundled.Count -gt 0) {
        $sig = Get-AuthenticodeSignature $bundled[0].FullName
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
            Show-Message "Kurulum klasöründeki Python kurulum dosyasının imzası doğrulanamadı:`n$($bundled[0].FullName)`n`nDosya python.org'dan yeniden indirilmeli."
            exit 1
        }
        $p = Start-Process -FilePath $bundled[0].FullName -Wait -PassThru -ArgumentList @(
            '/quiet', 'InstallAllUsers=1', 'PrependPath=1', 'Include_tcltk=1', 'Include_launcher=1',
            'Include_test=0', 'Include_doc=0', 'Shortcuts=0')
        if ($p.ExitCode -ne 0) {
            Show-Message "Python kurulamadı (çıkış kodu $($p.ExitCode))."
            exit 1
        }
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
        $py = Find-Python
    }
}
if (-not $py) {
    Show-Message ("GÖKVATAN için Python 3.11 veya üzeri gerekir ve bu bilgisayarda bulunamadı.`n`n" +
        "python.org adresinden Windows kurulum programı indirilip 'Customize installation' ile kurulmalı:`n" +
        "  - tcl/tk and IDLE`n  - Install Python for all users`n`n" +
        "İnternet erişimi olmayan bilgisayarlar için python-3.12.x-amd64.exe dosyası bu klasöre konursa " +
        "sihirbaz Python'u kendisi kurar.")
    exit 1
}
$pyw = Join-Path (Split-Path $py -Parent) 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $py }
Start-Process -FilePath $pyw -ArgumentList @('-E', '-s', "`"$Root\kurulum.pyw`"") -WorkingDirectory $Root
