<#
.SYNOPSIS
  Aggiorna Local AI Creative Studio: app, motori, modelli e database, con backup e rollback.
.DESCRIPTION
  Uso tipico (come per la SV Suite): estrai la nuova release in una cartella e lancia AGGIORNA.bat da li.
  L'installazione esistente viene riconosciuta, i dati restano dove sono, la cartella dell'app precedente
  resta disponibile per tornare indietro.
.EXAMPLE
  AGGIORNA.bat                          aggiorna tutto cio che e gia installato
  AGGIORNA.bat -Profili MUSIC,VIDEO     aggiunge profili
  AGGIORNA.bat -SpostaDati models D:\ModelliAI   sposta una categoria di dati con verifica SHA-256
  AGGIORNA.bat -Rollback                torna alla cartella app precedente
#>
param(
    [string[]]$Profili,
    [string]$SpostaDati,
    [string]$Destinazione,
    [switch]$Rollback,
    [switch]$SenzaTest,
    [switch]$ConsentiNonFirmata,
    [switch]$EsclusioneDefender
)
. (Join-Path $PSScriptRoot 'common.ps1')

$logDir = Get-DataPath 'logs'
Start-Transcript -Path (Join-Path $logDir 'update.log') -Append | Out-Null
$infoFile = Join-Path $script:LacsHome 'install.json'
try {
    Get-ChildItem -Recurse -Path $script:AppRoot -File | Unblock-File -ErrorAction SilentlyContinue
    if (-not (Test-Path $infoFile)) { Fail "Nessuna installazione trovata in $($script:LacsHome): usa INSTALLA.bat" }
    $info = Get-Content $infoFile -Raw | ConvertFrom-Json
    $version = (Get-Content (Join-Path $script:AppRoot 'VERSION') -Raw).Trim()
    Write-Host ""
    Write-Host "  LOCAL AI CREATIVE STUDIO - AGGIORNAMENTO" -ForegroundColor Cyan
    Write-Host "  Installata: $($info.version) in $($info.app_root)"
    Write-Host "  Questa release: $version in $($script:AppRoot)"

    if ($Rollback) {
        if (-not $info.PSObject.Properties['previous_app_root'] -or -not (Test-Path $info.previous_app_root)) { Fail 'Nessuna versione precedente disponibile' }
        Stop-Studio
        $prev = $info.previous_app_root
        $script:AppRoot = $prev
        $pv = (Get-Content (Join-Path $prev 'VERSION') -Raw).Trim()
        Write-Step "Ripristino della versione $pv"
        $lastBackup = Get-ChildItem (Get-DataPath 'backups') -Filter '*_pre_update.zip' | Sort-Object Name -Descending | Select-Object -First 1
        if ($lastBackup) {
            Write-Info "Ripristino del database dal backup pre-aggiornamento $($lastBackup.Name)"
            Invoke-AppPython @('-m', 'backend.app.cli', 'restore', $lastBackup.Name, '--yes')
        }
        $info.app_root = $prev; $info.version = $pv; $info.previous_app_root = $null
        [IO.File]::WriteAllText($infoFile, ($info | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
        Install-WebView2 | Out-Null
        New-Shortcuts
        Write-Host "  ROLLBACK COMPLETATO alla versione $pv" -ForegroundColor Green
        exit 0
    }

    if (-not $Rollback) { Assert-ReleaseSignature -InstalledRoot $info.app_root -AllowUnsigned:$ConsentiNonFirmata }
    if ($EsclusioneDefender) { Add-StudioAsrExclusion }
    elseif (Test-AsrBlocksStudio) { Show-AsrAdvice }

    if ($SpostaDati) {
        if (-not $Destinazione) { Fail 'Indica -Destinazione <cartella>' }
        Stop-Studio
        Write-Step "Spostamento '$SpostaDati' in $Destinazione (copia + verifica SHA-256)"
        Invoke-AppPython @('-m', 'backend.app.cli', 'move-data', $SpostaDati, $Destinazione)
        if ($SpostaDati -eq 'models' -and (Get-LockEntry 'comfyui')) {
            Invoke-AppPython @('-m', 'backend.app.cli', 'comfy-paths', (Get-LockEntry 'comfyui').path)
        }
        Write-Host "  SPOSTAMENTO COMPLETATO. La cartella originale non e stata cancellata." -ForegroundColor Green
        exit 0
    }

    $manifest = Get-Manifest
    Read-Lock | Out-Null
    $current = @($info.profiles)
    $wanted = @($current)
    if ($Profili) { $wanted += @($Profili | ForEach-Object { $_.Split(',') } | ForEach-Object { $_.Trim().ToUpper() } | Where-Object { $_ }) }
    $wanted = @($wanted | Sort-Object -Unique)
    $ids = Expand-Profiles $manifest $wanted
    $gpu = Get-GpuSummary
    $s = Get-Settings
    $hw = if ($s -and $s.PSObject.Properties['profile'] -and $s.profile -and $s.profile -ne 'auto') { $s.profile } else { Get-HardwareProfile $gpu }

    Write-Step 'Arresto dello Studio e backup di sicurezza'
    Stop-Studio
    $oldRoot = $info.app_root
    if ((Test-Path (Join-Path $oldRoot 'backend')) -and (Test-Path (Get-VenvPython 'app'))) {
        $script:AppRoot, $newRoot = $oldRoot, $script:AppRoot
        Invoke-AppPython @('-m', 'backend.app.cli', 'backup', '--kind', 'pre_update')
        $script:AppRoot = $newRoot
        Write-Ok 'Backup pre-aggiornamento creato (database + asset, con manifest SHA-256)'
    }

    Test-Prerequisites (Get-ProfilesSizeGb $manifest $ids)
    Write-Step "Componenti ($($wanted -join ', '))"
    Install-Components $ids $manifest $gpu $hw

    Write-Step 'Migrazione database'
    Invoke-AppPython @('-m', 'backend.app.cli', 'migrate')

    if (-not $SenzaTest) {
        Write-Step 'Autotest'
        Invoke-Uv @('pip', 'install', '--python', (Get-VenvPython 'app'), 'pytest==9.2.0')
        try { Invoke-AppPython @('-m', 'backend.app.cli', 'selftest') }
        catch {
            Write-Warn2 'Autotest fallito: la nuova versione non viene attivata. Restano attivi app e dati precedenti.'
            throw
        }
        Write-Ok 'Autotest superato'
    }

    $prevRoot = if ($oldRoot -ne $script:AppRoot) { $oldRoot } else { $null }
    Write-InstallInfo $wanted $version
    if ($prevRoot) {
        $info2 = Get-Content $infoFile -Raw | ConvertFrom-Json
        $info2 | Add-Member -Force -NotePropertyName previous_app_root -NotePropertyValue $prevRoot
        [IO.File]::WriteAllText($infoFile, ($info2 | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
    }
    Install-WebView2 | Out-Null
    New-Shortcuts
    Register-Uninstall $version
    Write-Host ""
    Write-Host "  AGGIORNAMENTO COMPLETATO a $version" -ForegroundColor Green
    if ($prevRoot) { Write-Host "  Versione precedente conservata in $prevRoot (AGGIORNA.bat -Rollback per tornare indietro)" }
    exit 0
}
catch {
    Write-Host ""
    Write-Host "  AGGIORNAMENTO NON COMPLETATO" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  Log: $(Join-Path $logDir 'update.log')"
    exit 1
}
finally { Stop-Transcript | Out-Null }
