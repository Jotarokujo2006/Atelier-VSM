@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 benchmark_groq.py
set "result=%errorlevel%"
pause
exit /b %result%
