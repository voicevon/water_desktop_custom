@echo off
cd /d "%~dp0"
echo [1/2] Building WaterDesktopCustom executable...
pyinstaller --noconfirm --clean --onedir --windowed --name WaterDesktopCustom --exclude-module PyQt6 --paths . src\main.py
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed!
    exit /b 1
)
echo [2/2] Build succeeded: dist\WaterDesktopCustom\WaterDesktopCustom.exe
