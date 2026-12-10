@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/3] Building WaterDesktopCustom executable...
pyinstaller --noconfirm --clean --onedir --windowed --name WaterDesktopCustom --exclude-module PyQt6 --paths . src\main.py
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed!
    exit /b 1
)
echo [2/3] Copying user guide to dist\WaterDesktopCustom\使用说明.txt...
copy /Y "README.md" "dist\WaterDesktopCustom\使用说明.txt" >nul
if errorlevel 1 (
    echo [ERROR] Failed to copy README.md to dist\WaterDesktopCustom\使用说明.txt!
    exit /b 1
)
echo [3/3] Build succeeded: dist\WaterDesktopCustom\WaterDesktopCustom.exe
