@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist libmpv-2.dll powershell -NoProfile -ExecutionPolicy Bypass -File tools\get-libmpv.ps1
where pyw >nul 2>nul && ( start "" pyw -3 kinosal.py & exit /b )
where pythonw >nul 2>nul && ( start "" pythonw kinosal.py & exit /b )
python kinosal.py
