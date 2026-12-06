<#
.SYNOPSIS
  Disinstalla Local AI Creative Studio distinguendo app, motori, modelli e dati personali (sez. 42).
  I progetti e i backup NON vengono mai eliminati senza una conferma esplicita e separata.
#>
param([switch]$RimuoviModelli, [switch]$RimuoviProgetti, [switch]$Silenzioso)
. (Join-Path $PSScriptRoot 'common.ps1')

# il log resta nella cartella dei dati (che non viene rimossa senza conferma): il collaudo lo legge alla reinstallazione
$logDir = Get-DataPath 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
Start-Transcript -Path (Join-Path $logDir 'uninstall.log') -Append | Out-Null
Write-Host ""
Write-Host "  LOCAL AI CREATIVE STUDIO - DISINSTALLAZIONE" -ForegroundColor Cyan
Stop-Studio
$tools = Get-DataPath 'tools'
$models = Get-DataPath 'models'
$items = @(
    @{ name = 'Motori e ambienti Python (Ollama, ComfyUI, FFmpeg, Godot, venv)'; path = $tools; default = $true },
    @{ name = 'Cache e download temporanei'; path = (Get-DataPath 'cache'); default = $true },
    @{ name = 'Modelli AI (decine di GB)'; path = $models; default = [bool]$RimuoviModelli }
)
foreach ($it in $items) {
    $ans = if ($it.default) { 'S' } else { 'N' }
    $r = if ($Silenzioso) { $ans } else { Read-Host ("  Rimuovere {0}? [{1}]  ({2})" -f $it.name, $ans, $it.path) }
    if (-not $r) { $r = $ans }
    if ($r -match '^[sSyY]' -and (Test-Path $it.path)) { Remove-Item -Recurse -Force $it.path; Write-Ok "Rimosso: $($it.name)" }
}
$data = @((Get-DataPath 'database'), (Get-DataPath 'assets'), (Get-DataPath 'exports'), (Get-DataPath 'backups'))
Write-Host ""
Write-Host "  PROGETTI E DATI PERSONALI:" -ForegroundColor Yellow
$data | ForEach-Object { Write-Host "    $_" }
$keep = $true
if ($RimuoviProgetti -and -not $Silenzioso) {  # mai senza la conferma scritta
    $c = Read-Host "  Per eliminare DEFINITIVAMENTE progetti, asset, export e backup scrivi ELIMINA"
    if ($c -ceq 'ELIMINA') { $keep = $false }
}
if ($keep) { Write-Ok 'Progetti e backup conservati (puoi reinstallare e ritrovarli).' }
else { $data | ForEach-Object { if (Test-Path $_) { Remove-Item -Recurse -Force $_ } }; Write-Ok 'Dati personali eliminati.' }

foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'Local AI Creative Studio'))) {
    $l = Join-Path $dir 'Local AI Creative Studio.lnk'
    if (Test-Path $l) { Remove-Item -Force $l }
}
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Programs')) 'Local AI Creative Studio')
# cache del WebView2 dell'app desktop (nessun dato dei progetti)
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $env:LOCALAPPDATA 'it.sv.localaicreativestudio')
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalAICreativeStudio'
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $script:LacsHome 'install.json')
Write-Host ""
Write-Host "  DISINSTALLAZIONE COMPLETATA. La cartella dell'app ($($script:AppRoot)) si puo cancellare a mano." -ForegroundColor Green
Stop-Transcript | Out-Null
