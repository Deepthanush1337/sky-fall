@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto setup
".venv\Scripts\python.exe" -c "import skyfall.desktop.window" >nul 2>nul
if errorlevel 1 goto setup
start "" ".venv\Scripts\pythonw.exe" -m skyfall desktop
exit /b 0

:setup
echo Install Python 3.12 or 3.13 and run these commands from the Skyfall folder.
echo   py -3.12 -m venv .venv
echo   .venv\Scripts\python -m pip install -e ".[desktop,voice,local-stt]"
pause
exit /b 1
