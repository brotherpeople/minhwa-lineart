@echo off
rem Minhwa line-art converter - Windows installer. Double-click to run.
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0payload\install.ps1"
echo.
pause
