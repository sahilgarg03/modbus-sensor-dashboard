@echo off
REM ==============================================================================
REM  1-Click Standalone Windows Executable (.exe) Builder
REM  ESP Wi-Fi Configurator & Temperature/Humidity Logger Utility
REM ==============================================================================

echo.
echo ====================================================================
echo   Building ESP Wi-Fi Configurator Standalone Executable (.exe)
echo ====================================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not found in system PATH.
    echo Please install Python 3.8+ from https://www.python.org and check "Add Python to PATH".
    pause
    exit /b 1
)

echo [*] Installing PyInstaller if needed...
python -m pip install pyinstaller

echo [*] Compiling standalone Windows .exe...
python build_exe.py

if errorlevel 1 (
    echo [ERROR] Build failed.
    pause
    exit /b 1
)

echo.
echo ====================================================================
echo   Build completed successfully!
echo   The .exe is located in the 'dist' folder:
echo   dist\ESP_WiFi_Configurator.exe
echo ====================================================================
echo.
pause
