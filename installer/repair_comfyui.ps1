<#
.SYNOPSIS
  Ripara l'ambiente di ComfyUI (PyTorch per la GPU + prova di avvio) senza rifare il resto dell'installazione.
.EXAMPLE
  RIPARA_COMFYUI.bat              rifa l'ambiente di ComfyUI
  (AVVIA.bat lo lancia da solo con -SeServe quando ComfyUI e stato installato con DirectML, non piu supportato)
#>
param(
    [switch]$SeServe,
    [switch]$Forza,      # dall'app (Sistema > Motori): ripara anche se l'installazione sembra a posto
    [switch]$DaLauncher, # lanciato dallo Studio (collegamento del desktop): lo Studio resta aperto
    [string]$Gpu,        # solo per le prove: nome GPU da simulare (es. "AMD Radeon RX 6600")
    [string]$Backend     # solo per le prove: cuda, directml, cpu
)
. (Join-Path $PSScriptRoot 'common.ps1')

$logDir = Get-DataPath 'logs'
Read-Lock | Out-Null
if (($SeServe -or $DaLauncher) -and -not $Forza -and -not (Test-ComfyStale)) { exit 0 }
if (-not (Get-LockEntry 'comfyui')) { Write-Host '  ComfyUI non e installato: usa INSTALLA.bat'; exit 0 }
Start-Transcript -Path (Join-Path $logDir 'repair.log') -Append | Out-Null
try {
    Write-Host ""
    Write-Host "  LOCAL AI CREATIVE STUDIO - RIPARAZIONE DI COMFYUI" -ForegroundColor Cyan
    if (($SeServe -or $DaLauncher) -and -not $Forza) { Write-Info 'ComfyUI era installato con DirectML, che la versione attuale non supporta: lo sistemo (una volta sola).' }
    if (-not $DaLauncher) { Stop-Studio }   # dal launcher ComfyUI non e avviato: lo Studio resta aperto
    $gpuInfo = Get-GpuSummary
    if (-not $Gpu -and $env:LACS_PROVA_GPU) { $Gpu = $env:LACS_PROVA_GPU }              # solo prove automatiche
    if (-not $Backend -and $env:LACS_PROVA_BACKEND) { $Backend = $env:LACS_PROVA_BACKEND }
    if ($Gpu) { $gpuInfo.name = $Gpu; $gpuInfo.vendor = 'AMD' }
    if ($Backend) { $gpuInfo.backend = $Backend }
    Write-Ok ("GPU: {0} - backend {1}" -f $gpuInfo.name, $gpuInfo.backend)
    $spec = (Get-Manifest).components.comfyui
    Install-GitArchive 'comfyui' $spec $gpuInfo
    $e = Get-LockEntry 'comfyui'
    Write-Host ""
    # il collegamento del desktop e install.json puntano a questa versione dell'app (prima potevano restare
    # su una cartella vecchia, con un launcher che non sa riparare ComfyUI)
    $infoFile = Join-Path $script:LacsHome 'install.json'
    if (Test-Path $infoFile) {
        $info = Get-Content $infoFile -Raw | ConvertFrom-Json
        $version = (Get-Content (Join-Path $script:AppRoot 'VERSION') -Raw).Trim()
        if ($info.app_root -ne $script:AppRoot) { Write-Info "Collegamento del desktop aggiornato a $($script:AppRoot)" }
        Write-InstallInfo @($info.profiles) $version
        try { New-Shortcuts } catch { Write-Warn2 "Collegamento non aggiornato: $($_.Exception.Message)" }
    }
    Write-Host ""
    Write-Host ("  COMFYUI PRONTO (PyTorch {0}, {1})" -f $e.torch, $e.backend) -ForegroundColor Green
    if ($DaLauncher) { Write-Host '  ComfyUI parte ora nello Studio. Questa finestra si chiude da sola.'; Start-Sleep -Seconds 8 }
    exit 0
}
catch {
    Write-Host ""
    Write-Host "  RIPARAZIONE NON COMPLETATA" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  Log: $(Join-Path $logDir 'repair.log')"
    if ($DaLauncher) { Read-Host '  Premi Invio per chiudere' | Out-Null }
    exit 1
}
finally { Stop-Transcript | Out-Null }
