@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop_line_bot.ps1"
set "BOT_EXIT=%ERRORLEVEL%"
pause
exit /b %BOT_EXIT%
