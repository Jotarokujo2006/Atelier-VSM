@echo off
setlocal
cd /d "%~dp0"
echo Atelier VSM - Groq ou Qwen local
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-vsm.ps1" -Groq
set "result=%errorlevel%"
pause
exit /b %result%
