@echo off
rem Diagnostica rapida: hardware, componenti installati, stato database.
chcp 65001 >nul
cd /d "%~dp0"
if not defined LACS_HOME set "LACS_HOME=%LOCALAPPDATA%\LocalAICreativeStudio"
set "PY=%LACS_HOME%\tools\venvs\app\Scripts\python.exe"
if not exist "%PY%" (echo Ambiente non installato: esegui INSTALLA.bat & pause & exit /b 1)
"%PY%" -m backend.app.cli hardware
"%PY%" -m backend.app.cli info
"%~dp0bin\StudioLauncher.exe" -check
pause
