@echo off
setlocal
title NaviLink PC
cd /d "%~dp0"

if not exist "navilink\main.py" (
  echo The folder navilink is not next to this file.
  echo Unpack the whole zip into a folder first, then start this file again.
  echo.
  pause
  exit /b 1
)

set "PY="
py -3 -c "import json" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto run
python -c "import json" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto run
python3 -c "import json" >nul 2>nul
if not errorlevel 1 set "PY=python3"
if defined PY goto run

echo Python 3 was not found on this PC. NaviLink PC needs it.
echo.
echo Install Python from https://www.python.org/downloads/ and tick
echo "Add python.exe to PATH" on the first page of the installer,
echo or install "Python 3" from the Microsoft Store.
echo Then start this file again.
echo.
pause
exit /b 1

:run
%PY% -m navilink %*
echo.
echo NaviLink PC has stopped.
pause
