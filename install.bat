@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo === Kinosál – instalace (Windows) ===

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
    echo Python 3 nenalezen – instaluji přes winget...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    set "PY=py -3"
)

echo.
echo ^> Python moduly...
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
if errorlevel 1 ( echo CHYBA při instalaci modulů. & pause & exit /b 1 )

echo.
echo ^> libmpv (přehrávací jádro)...
if not exist libmpv-2.dll powershell -NoProfile -ExecutionPolicy Bypass -File tools\get-libmpv.ps1
if not exist libmpv-2.dll (
    echo.
    echo Nepodařilo se stáhnout libmpv-2.dll. Stáhněte ručně "mpv-dev-x86_64-*.7z" z
    echo https://github.com/shinchiro/mpv-winbuild-cmake/releases a libmpv-2.dll dejte do této složky.
)

echo.
echo ^> Zástupce na ploše...
for /f "delims=" %%i in ('%PY% -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"') do set "PYW=%%i"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Kinosál.lnk'); $s.TargetPath='%PYW%'; $s.Arguments='\"%~dp0kinosal.py\"'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0data\kinosal.ico'; $s.Save()"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Programs')+'\Kinosál.lnk'); $s.TargetPath='%PYW%'; $s.Arguments='\"%~dp0kinosal.py\"'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0data\kinosal.ico'; $s.Save()"

echo.
echo Hotovo. Kinosál spustíte zástupcem na ploše nebo souborem spustit.bat
pause
