@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "BOT_PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist ".env" (
    copy /Y ".env.example" ".env" >nul
    if errorlevel 1 exit /b 1
    echo Created .env in this folder.
    echo Fill in the LINE credentials and run START again. See README.md.
    pause
    exit /b 1
)

if not exist "%BOT_PYTHON%" (
    echo Creating the Python environment for this folder...
    py -3 -m venv ".venv"
    if errorlevel 1 python -m venv ".venv"
    if not exist "%BOT_PYTHON%" goto setup_failed
)

if not exist ".venv\pairing-requirements-installed" (
    "%BOT_PYTHON%" -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 goto setup_failed
    type nul > ".venv\pairing-requirements-installed"
)

"%BOT_PYTHON%" -B -X utf8 "%~dp0start_line_bot.py"
set "BOT_EXIT=%ERRORLEVEL%"
pause
exit /b %BOT_EXIT%

:setup_failed
echo Python setup failed. Install Python 3.11 or newer and retry with internet access.
pause
exit /b 1
