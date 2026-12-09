<#
.SYNOPSIS
  Installa Local AI Creative Studio da zero con tutti i motori open source e i modelli del profilo scelto.
.EXAMPLE
  INSTALLA.bat                               (menu interattivo)
  INSTALLA.bat -Profili COMPLETE -Silenzioso
  INSTALLA.bat -Profili CORE,COMIC -CartellaModelli D:\ModelliAI
#>
param(
    [string[]]$Profili,
    [string]$CartellaModelli,
    [string]$CartellaProgetti,
    [ValidateSet('basic', 'balanced', 'quality')][string]$ProfiloHardware,
    [string]$Autore,
    [switch]$Silenzioso,
    [switch]$SenzaTest,
    [switch]$ConsentiNonFirmata,
    [switch]$EsclusioneDefender
)
. (Join-Path $PSScriptRoot 'common.ps1')

New-Item -ItemType Directory -Force -Path $script:LacsHome | Out-Null
$logDir = Get-DataPath 'logs'
Start-Transcript -Path (Join-Path $logDir 'install.log') -Append | Out-Null
try {
    Get-ChildItem -Recurse -Path $script:AppRoot -File | Unblock-File -ErrorAction SilentlyContinue
    $version = (Get-Content (Join-Path $script:AppRoot 'VERSION') -Raw).Trim()
    Write-Host ""
    Write-Host "  LOCAL AI CREATIVE STUDIO $version - INSTALLAZIONE" -ForegroundColor Cyan
    Write-Host "  App: $($script:AppRoot)"
    Write-Host "  Dati e motori: $($script:LacsHome)"
    Assert-ReleaseSignature -AllowUnsigned:$ConsentiNonFirmata
    if ($EsclusioneDefender) { Add-StudioAsrExclusion }
    elseif (Test-AsrBlocksStudio) { Show-AsrAdvice }

    if ($script:AppRoot -match 'OneDrive') {
        Write-Warn2 "L'app e in una cartella OneDrive: va bene per il codice, ma database, modelli e motori"
        Write-Warn2 "vengono installati in $($script:LacsHome) (fuori da OneDrive) per evitare sincronizzazioni di decine di GB."
    }

    # --- cartelle dati scelte dall'utente (sez. 39)
    $paths = @{}
    if ($CartellaModelli) { $paths['models'] = $CartellaModelli }
    if ($CartellaProgetti) { $paths['assets'] = (Join-Path $CartellaProgetti 'assets'); $paths['exports'] = (Join-Path $CartellaProgetti 'exports') }
    if ($paths.Count) { Save-SettingsPatch @{ paths = $paths } }
    if ($Autore) { Save-SettingsPatch @{ author = $Autore } }

    $manifest = Get-Manifest
    Read-Lock | Out-Null
    $gpu = Get-GpuSummary
    $hw = if ($ProfiloHardware) { $ProfiloHardware.ToLower() } else { Get-HardwareProfile $gpu }
    Write-Step 'Hardware'
    if ($gpu.vendor -eq 'none') { Write-Warn2 'Nessuna GPU dedicata rilevata: verra usata la CPU' }
    else { Write-Ok ("GPU: {0} {1} GB VRAM dedicata - backend {2}" -f $gpu.name, $gpu.vram_gb, $gpu.backend) }
    Write-Ok "Profilo hardware: $hw (modificabile da Sistema > Impostazioni)"
    Save-SettingsPatch @{ profile = $hw; models = @{ llm = $manifest.components.'llm-main'.model; llm_fast = $manifest.components.'llm-main'.model; embedding = $manifest.components.'embed'.model; vision = '' } }

    if (-not $Profili) {
        if ($Silenzioso) { $Profili = @('CORE') }
        else {
            Write-Step 'Scegli cosa installare'
            $names = @($manifest.profiles.PSObject.Properties | ForEach-Object Name)
            for ($i = 0; $i -lt $names.Count; $i++) {
                $ids = Expand-Profiles $manifest @($names[$i])
                Write-Host ("  {0}) {1,-10} {2}  (~{3} GB)" -f ($i + 1), $names[$i], $manifest.profiles.($names[$i]).label, (Get-ProfilesSizeGb $manifest $ids))
            }
            $ans = Read-Host ("  Numeri separati da virgola [invio = {0} COMPLETE]" -f $names.Count)
            if (-not $ans) { $ans = "$($names.Count)" }
            $Profili = @($ans.Split(',') | ForEach-Object { $names[[int]$_.Trim() - 1] })
        }
    }
    $Profili = @($Profili | ForEach-Object { $_.Split(',') } | ForEach-Object { $_.Trim().ToUpper() } | Where-Object { $_ })
    $ids = Expand-Profiles $manifest $Profili
    $need = Get-ProfilesSizeGb $manifest $ids
    Write-Info ("Profili: {0} - componenti: {1}" -f ($Profili -join ', '), $ids.Count)
    Test-Prerequisites $need

    if (-not $Silenzioso) {
        $ok = Read-Host "  Procedere con il download di circa $need GB? (S/N)"
        if ($ok -notmatch '^[sSyY]') { Write-Host 'Installazione annullata.'; exit 1 }
    }

    Install-Components $ids $manifest $gpu $hw

    Write-Step 'Database e workflow'
    Invoke-AppPython @('-m', 'backend.app.cli', 'migrate')

    if (-not $SenzaTest) {
        Write-Step 'Autotest (cartella temporanea: i tuoi dati non vengono toccati)'
        Invoke-Uv @('pip', 'install', '--python', (Get-VenvPython 'app'), 'pytest==9.2.0')
        Invoke-AppPython @('-m', 'backend.app.cli', 'selftest')
        Write-Ok 'Autotest superato'
    }

    Write-InstallInfo $Profili $version
    Install-WebView2 | Out-Null
    New-Shortcuts
    Register-Uninstall $version

    Write-Host ""
    Write-Host "  INSTALLAZIONE COMPLETATA" -ForegroundColor Green
    Write-Host "  Avvia con il collegamento 'Local AI Creative Studio' oppure AVVIA.bat"
    Write-Host "  Per aggiungere profili in futuro: AGGIORNA.bat -Profili MUSIC,VIDEO"
    exit 0
}
catch {
    Write-Host ""
    Write-Host "  INSTALLAZIONE NON COMPLETATA" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  I componenti gia installati restano validi: rieseguendo INSTALLA.bat si riprende da qui."
    Write-Host "  Log: $(Join-Path $logDir 'install.log')"
    exit 1
}
finally {
    Stop-Transcript | Out-Null
}
