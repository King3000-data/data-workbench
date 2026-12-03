@echo off
cd /d "%~dp0"
set "DWPY=%LOCALAPPDATA%\JaredKing\DataWorkbench\venv\Scripts\pythonw.exe"
rem Already set up: open Data Workbench in its own window and close this console right away.
if exist "%DWPY%" (
  start "" "%DWPY%" "%~dp0start.py" %*
  exit /b 0
)
rem First time (or after an update that moved the setup): install Python packages, then open.
title Data Workbench setup
echo Setting up Data Workbench. This happens once and takes a minute or two...
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 start.py %*
) else (
  python start.py %*
)
if errorlevel 1 (
  echo.
  echo Data Workbench could not start. Read the message above, then press a key to close.
  pause >nul
)
