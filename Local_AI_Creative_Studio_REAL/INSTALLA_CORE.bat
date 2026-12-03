@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.12+ richiesto.&pause&exit /b 1)
python -m venv .venv || goto :err
.venv\Scripts\python.exe -m pip install --upgrade pip || goto :err
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto :err
.venv\Scripts\python.exe tests\smoke.py || goto :err
echo CORE INSTALLATO E TESTATO.
pause
exit /b 0
:err
echo INSTALLAZIONE CORE FALLITA.
pause
exit /b 1
