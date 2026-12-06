@echo off
rem Collaudo P12 dalla riga di comando: esegue gli scenari automatici con i motori reali e salva sul Desktop
rem lo zip del rapporto da inviare. Tenere lo Studio APERTO (LACS.exe): servono Ollama e ComfyUI avviati.
rem I passi guidati (rete staccata, disco esterno, app desktop, installazione) e i giudizi si fanno nella pagina Collaudo.
chcp 65001 >nul
cd /d "%~dp0"
if not defined LACS_HOME set "LACS_HOME=%LOCALAPPDATA%\LocalAICreativeStudio"
set "PY=%LACS_HOME%\tools\venvs\app\Scripts\python.exe"
if not exist "%PY%" (echo Ambiente non installato: esegui INSTALLA.bat & pause & exit /b 1)
set "PYTHONUTF8=1"
"%PY%" -m backend.app.cli acceptance --bench auto --report "%USERPROFILE%\Desktop" %*
pause
