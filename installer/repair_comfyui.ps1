<#
.SYNOPSIS
  Ripara l'ambiente di ComfyUI (PyTorch per la GPU + prova di avvio) senza rifare il resto dell'installazione.
.EXAMPLE
  RIPARA_COMFYUI.bat              rifa l'ambiente di ComfyUI
  (AVVIA.bat lo lancia da solo con -SeServe quando ComfyUI e stato installato con DirectML, non piu supportato)
#>
param(
    [switch]$SeServe,
    [string]$Gpu,        # solo per le prove: nome GPU da simulare (es. "AMD Radeon RX 6600")
    [string]$Backend     # solo per le prove: cuda, directml, cpu
)
. (Join-Path $PSScriptRoot 'common.ps1')

$logDir = Get-DataPath 'logs'
Read-Lock | Out-Null
if ($SeServe -and -not (Test-ComfyStale)) { exit 0 }
if (-not (Get-LockEntry 'comfyui')) { Write-Host '  ComfyUI non e installato: usa INSTALLA.bat'; exit 0 }
Start-Transcript -Path (Join-Path $logDir 'repair.log') -Append | Out-Null
try {
    Write-Host ""
    Write-Host "  LOCAL AI CREATIVE STUDIO - RIPARAZIONE DI COMFYUI" -ForegroundColor Cyan
    if ($SeServe) { Write-Info 'ComfyUI era installato con DirectML, che la versione attuale non supporta: lo sistemo (una volta sola).' }
    Stop-Studio
    $gpuInfo = Get-GpuSummary
    if ($Gpu) { $gpuInfo.name = $Gpu; $gpuInfo.vendor = 'AMD' }
    if ($Backend) { $gpuInfo.backend = $Backend }
    Write-Ok ("GPU: {0} - backend {1}" -f $gpuInfo.name, $gpuInfo.backend)
    $spec = (Get-Manifest).components.comfyui
    Install-GitArchive 'comfyui' $spec $gpuInfo
    $e = Get-LockEntry 'comfyui'
    Write-Host ""
    Write-Host ("  COMFYUI PRONTO (PyTorch {0}, {1})" -f $e.torch, $e.backend) -ForegroundColor Green
    exit 0
}
catch {
    Write-Host ""
    Write-Host "  RIPARAZIONE NON COMPLETATA" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  Log: $(Join-Path $logDir 'repair.log')"
    exit 1
}
finally { Stop-Transcript | Out-Null }
