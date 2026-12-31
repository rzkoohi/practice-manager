@echo off
setlocal EnableExtensions
rem ============================================================
rem  Practice Manager — one-click launcher
rem  Double-click this file. That's it.
rem ============================================================
title Practice Manager
cd /d "%~dp0"

echo.
echo  ==============================================
echo    Practice Manager — starting...
echo  ==============================================
echo.

rem --- 1) Find Python (py launcher first, then python on PATH) ---
set "PYCMD="
where py >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD (
    where python >nul 2>nul && set "PYCMD=python"
)
if not defined PYCMD (
    echo  [ERROR] Python was not found on this computer.
    echo.
    echo  Please install Python first:
    echo    1. Open https://www.python.org/downloads/
    echo    2. Download and run the installer
    echo    3. IMPORTANT: tick "Add python.exe to PATH"
    echo       on the first install screen
    echo    4. Then double-click this file again.
    echo.
    pause
    exit /b 1
)

rem --- 2) Make sure the required packages are installed ---
%PYCMD% -c "import fastapi, uvicorn, itsdangerous, openai, requests, numpy, imageio_ffmpeg" >nul 2>nul
if errorlevel 1 (
    echo  First-time setup: installing required packages...
    echo  This happens only once and needs internet.
    echo.
    %PYCMD% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo  [ERROR] Package installation failed.
        echo  Check your internet connection and try again.
        echo.
        pause
        exit /b 1
    )
    echo.
    echo  Packages installed successfully.
    echo.
)

rem --- 3) Start the app (opens your browser automatically) ---
echo  Starting Practice Manager at http://127.0.0.1:8765
echo  Keep this window open while using the app.
echo  Close this window or press Ctrl+C to stop.
echo.
%PYCMD% run.py

echo.
echo  Practice Manager stopped.
pause
