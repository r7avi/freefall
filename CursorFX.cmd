@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo The Freefall Python environment is missing. See JARVIS.md for setup.
    pause
    exit /b 1
)
if /i "%~1"=="--shortcut" (
    ".venv\Scripts\python.exe" -X utf8 scripts\cursorfx\shortcut.py %2
    exit /b
)
if /i "%~1"=="--restore-cursor" (
    ".venv\Scripts\python.exe" -X utf8 scripts\cursorfx\restore.py
    exit /b
)
start "" ".venv\Scripts\pythonw.exe" -X utf8 scripts\cursorfx\app.py
