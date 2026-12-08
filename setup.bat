@echo off
cd /d "%~dp0"
python -c "import sys, tkinter; assert sys.version_info >= (3,11)" || goto missing
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto failed
)
if /i "%~1"=="--runtime-only" goto done
choice /C YN /N /M "Install optional free Playwright and Chromium test dependencies? [Y/N] "
if errorlevel 2 goto done
".venv\Scripts\python.exe" -m pip install -r requirements-test.txt || goto failed
set "PLAYWRIGHT_BROWSERS_PATH=0"
".venv\Scripts\python.exe" -m playwright install chromium || goto failed
:done
echo Setup complete. Double-click start.bat to open AutoCareer AI.
exit /b 0
:missing
echo Install Python 3.11 or newer with Tkinter and add Python to PATH. Reopen this window and rerun setup.bat.
exit /b 1
:failed
echo Setup failed. See the error above, then rerun setup.bat.
exit /b 1
