@echo off
rem Local AI Creative Studio - rifa l'ambiente di ComfyUI (PyTorch adatto alla GPU) e prova ad avviarlo
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\repair_comfyui.ps1" %*
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
