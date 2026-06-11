@echo off
echo ============================================
echo  Roblox Auto-Rejoin - Build Script
echo ============================================
echo.

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH. Install Python 3.10+ first.
    pause & exit /b 1
)

:: Install deps
echo [1/3] Installing dependencies...
pip install psutil pywin32 pyinstaller --quiet

:: Build exe
echo [2/3] Compiling to .exe (this takes ~30 seconds)...
python -m PyInstaller ^
    --onefile ^
    --noconsole ^
    --name "RobloxAutoRejoin" ^
    roblox_rejoin.py

if errorlevel 1 (
    echo [ERROR] Build failed. See above for details.
    pause & exit /b 1
)

echo [3/3] Done!
echo.
echo Your EXE is at:  dist\RobloxAutoRejoin.exe
echo.
pause
