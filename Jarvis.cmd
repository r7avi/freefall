@echo off
setlocal
cd /d "%~dp0"
title Freefall - Jarvis
if not exist ".venv\Scripts\python.exe" (
    echo Freefall is missing. See JARVIS.md for setup.
    pause
    exit /b 1
)
if "%~1"=="" (
    start "" ".venv\Scripts\pythonw.exe" -X utf8 scripts\jarvis_widget.py
    exit /b 0
)
if /i "%~1"=="--restore-cursor" (
    ".venv\Scripts\python.exe" -X utf8 scripts\cursorfx\restore.py
    exit /b
)
if /i "%~1"=="--console" (
    ".venv\Scripts\python.exe" -X utf8 scripts\jarvis.py
    exit /b
)
".venv\Scripts\python.exe" -X utf8 scripts\jarvis.py %*
if errorlevel 1 (
    if "%~1"=="" pause
    exit /b 1
)
