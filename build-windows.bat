@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo === Kinosál – sestavení pro Windows (PyInstaller + NSIS) ===
set "CI_MODE="
if /i "%~1"=="ci" set "CI_MODE=1"
set "PY=python"
if not defined CI_MODE where py >nul 2>nul && set "PY=py -3"
for /f "delims=" %%v in ('%PY% tools\version.py') do set "VER=%%v"
echo Verze: %VER%

%PY% -m pip install -r requirements.txt pyinstaller
set "NEED="
if not exist libmpv-2.dll set "NEED=1"
if not exist vulkan\vulkan-1.dll set "NEED=1"
if defined NEED powershell -NoProfile -ExecutionPolicy Bypass -File tools\get-libmpv.ps1
if not exist libmpv-2.dll ( echo Chybí libmpv-2.dll & (if not defined CI_MODE pause) & exit /b 1 )

if not exist vulkan\vulkan-1.dll ( echo Chybí vulkan-1.dll & (if not defined CI_MODE pause) & exit /b 1 )

%PY% -m PyInstaller --noconfirm --clean --windowed --name Kinosal ^
  --icon data\kinosal.ico ^
  --add-data "data;data" ^
  --add-binary "libmpv-2.dll;." ^
  --add-data "vulkan;vulkan" ^
  --collect-data guessit --collect-data babelfish --collect-data rebulk ^
  --collect-submodules smbprotocol --collect-submodules spnego ^
  --collect-submodules smb --collect-submodules nmb --collect-submodules pychromecast --collect-submodules zeroconf ^
  --hidden-import mpv ^
  kinosal.py
if errorlevel 1 ( echo Sestavení selhalo. & (if not defined CI_MODE pause) & exit /b 1 )

set "NSIS="
where makensis >nul 2>nul && set "NSIS=makensis"
if not defined NSIS if exist "%ProgramFiles(x86)%\NSIS\makensis.exe" set "NSIS=%ProgramFiles(x86)%\NSIS\makensis.exe"
if not defined NSIS if exist "%ProgramFiles%\NSIS\makensis.exe" set "NSIS=%ProgramFiles%\NSIS\makensis.exe"
if not defined NSIS if defined CI_MODE choco install nsis -y --no-progress && set "NSIS=%ProgramFiles(x86)%\NSIS\makensis.exe"
if not defined NSIS (
    echo NSIS nenalezen – instaluji přes winget...
    winget install -e --id NSIS.NSIS --accept-package-agreements --accept-source-agreements
    set "NSIS=%ProgramFiles(x86)%\NSIS\makensis.exe"
)
if not exist dist mkdir dist
"%NSIS%" /DVERSION=%VER% packaging\kinosal.nsi
if errorlevel 1 ( echo NSIS selhal. & (if not defined CI_MODE pause) & exit /b 1 )
echo.
echo Hotovo: dist\Kinosal-%VER%-Setup.exe  (přenosná verze: dist\Kinosal\Kinosal.exe)
if not defined CI_MODE pause
