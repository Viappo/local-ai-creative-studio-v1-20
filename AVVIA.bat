@echo off
rem Avvia lo Studio come applicazione desktop: finestra propria, nessun browser da aprire a mano.
rem L'app avvia il supervisore dei processi (Ollama, ComfyUI, backend, worker) e lo arresta alla chiusura.
cd /d "%~dp0"
rem ComfyUI installato con DirectML (versioni fino alla 1.35): lo ripara una volta prima di avviare
if exist "%~dp0installer\repair_comfyui.ps1" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\repair_comfyui.ps1" -SeServe
if errorlevel 1 pause
if exist "%~dp0bin\LACS.exe" (
  start "" "%~dp0bin\LACS.exe"
  if not errorlevel 1 exit /b 0
  goto bloccato
)
if exist "%~dp0bin\StudioLauncher.exe" (
  start "" "%~dp0bin\StudioLauncher.exe"
  if not errorlevel 1 exit /b 0
  goto bloccato
)
echo Launcher non trovato: esegui INSTALLA.bat
pause
exit /b 1
:bloccato
echo.
echo Windows non ha permesso di avviare lo Studio (spesso Defender: "Azione rischiosa bloccata"
echo in Sicurezza di Windows ^> Cronologia protezione). Soluzione: INSTALLA.bat -EsclusioneDefender
pause
exit /b 1
