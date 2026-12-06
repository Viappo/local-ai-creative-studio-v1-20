@echo off
rem Avvia lo Studio come applicazione desktop: finestra propria, nessun browser da aprire a mano.
rem L'app avvia il supervisore dei processi (Ollama, ComfyUI, backend, worker) e lo arresta alla chiusura.
cd /d "%~dp0"
if exist "%~dp0bin\LACS.exe" (
  start "" "%~dp0bin\LACS.exe"
  exit /b 0
)
if exist "%~dp0bin\StudioLauncher.exe" (
  start "" "%~dp0bin\StudioLauncher.exe"
  exit /b 0
)
echo Launcher non trovato: esegui INSTALLA.bat
pause
exit /b 1
