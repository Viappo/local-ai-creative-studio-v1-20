@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Ambiente non trovato. Esegui INSTALLA_BETA.bat&pause&exit /b 1)
start "Creative Studio Worker" /min cmd /c ".venv\Scripts\python.exe -m backend.app.worker >> workspace\logs\worker.log 2>&1"
start "Creative Studio Backend" /min cmd /c ".venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8080 >> workspace\logs\backend.log 2>&1"
powershell -NoProfile -Command "$ok=$false;1..45|%%{try{if((Invoke-WebRequest http://127.0.0.1:8080/api/health -UseBasicParsing -TimeoutSec 1).StatusCode -eq 200){$ok=$true;break}}catch{};Start-Sleep 1};if($ok){Start-Process http://127.0.0.1:8080}else{Write-Host 'Backend non pronto. Vedi workspace\logs\backend.log' -ForegroundColor Red;Read-Host}"
