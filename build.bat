@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo          AppBlocker - Windows build
echo ============================================

where py >nul 2>nul
if errorlevel 1 (
    echo Python Launcher py.exe not found. Install Python 3.11 or newer.
    pause
    exit /b 1
)

if not exist .venv (
    py -3 -m venv .venv
    if errorlevel 1 goto :error
)

call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto :error
pip install -r requirements.txt
if errorlevel 1 goto :error

pyinstaller --noconfirm --clean --onefile --windowed --name AppBlocker ^
  --collect-all PySide6 ^
  --hidden-import psutil ^
  main.py
if errorlevel 1 goto :error

echo.
echo Build complete: dist\AppBlocker.exe
echo.
pause
exit /b 0

:error
echo.
echo BUILD FAILED.
pause
exit /b 1
