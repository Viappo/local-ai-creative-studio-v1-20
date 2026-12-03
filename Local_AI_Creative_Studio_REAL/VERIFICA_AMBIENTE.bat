@echo off
cd /d "%~dp0"
echo === LOCAL AI CREATIVE STUDIO - DIAGNOSTICA ===
where python && python --version
where ffmpeg && ffmpeg -version | findstr /B "ffmpeg version"
where godot && godot --version
where ollama && ollama --version
powershell -NoProfile -Command "try{(Invoke-RestMethod http://127.0.0.1:11434/api/tags).models.name}catch{'Ollama API: OFFLINE'}"
powershell -NoProfile -Command "try{(Invoke-RestMethod http://127.0.0.1:8188/system_stats)|ConvertTo-Json -Depth 2}catch{'ComfyUI: OFFLINE'}"
pause
