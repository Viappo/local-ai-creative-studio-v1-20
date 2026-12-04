@echo off
rem Avvia lo Studio: il launcher avvia e sorveglia Ollama, ComfyUI, backend e worker, poi apre il browser.
cd /d "%~dp0"
if exist "%~dp0bin\StudioLauncher.exe" (
  start "" "%~dp0bin\StudioLauncher.exe"
  exit /b 0
)
echo Launcher non trovato: esegui INSTALLA.bat
pause
exit /b 1
