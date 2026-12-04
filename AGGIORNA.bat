@echo off
rem Local AI Creative Studio - aggiornamento di app, motori, modelli e database (backup automatico, rollback)
rem Esempi:  AGGIORNA.bat    |    AGGIORNA.bat -Profili MUSIC,VIDEO    |    AGGIORNA.bat -SpostaDati models -Destinazione D:\ModelliAI    |    AGGIORNA.bat -Rollback
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\update.ps1" %*
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
