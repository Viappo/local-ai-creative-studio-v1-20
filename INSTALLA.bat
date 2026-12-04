@echo off
rem Local AI Creative Studio - installazione completa (motori open source + modelli del profilo scelto)
rem Esempi:  INSTALLA.bat    |    INSTALLA.bat -Profili COMPLETE -Silenzioso    |    INSTALLA.bat -Profili CORE,COMIC -CartellaModelli D:\ModelliAI
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
