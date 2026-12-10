@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Set up Python and the .venv first, as described in the README.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -B -X utf8 start_line_bot.py
pause
