@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.12+ richiesto.&pause&exit /b 1)
python -m venv .venv || goto :err
.venv\Scripts\python.exe -m pip install --upgrade pip || goto :err
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto :err
.venv\Scripts\python.exe tests\beta.py || goto :err
echo BETA INSTALLATA E TESTATA.
pause
exit /b 0
:err
echo INSTALLAZIONE FALLITA. Controlla il messaggio precedente.
pause
exit /b 1
