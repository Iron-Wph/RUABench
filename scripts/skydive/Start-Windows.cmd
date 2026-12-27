@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
where py.exe >nul 2>nul
if not errorlevel 1 (
    py -3 -Bu start.py --open %*
) else (
    python -Bu start.py --open %*
)
if errorlevel 1 (
    echo Check Python 3.9+ and the Windows OpenSSH Client.
    pause
    exit /b 1
)
