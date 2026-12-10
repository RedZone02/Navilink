@echo off
setlocal
title NaviLink setup
cd /d "%~dp0"

if not exist "NaviLink.pyw" (
  echo NaviLink.pyw is not next to this file.
  echo Unpack the whole zip into a folder first, then start this file again.
  echo.
  pause
  exit /b 1
)

set "PY="
py -3 -c "import json" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto found
python -c "import json" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto found
python3 -c "import json" >nul 2>nul
if not errorlevel 1 set "PY=python3"
if defined PY goto found

echo Python 3 was not found on this PC. NaviLink needs it.
echo.
echo Install Python from https://www.python.org/downloads/ and tick
echo "Add python.exe to PATH" on the first page of the installer,
echo or install "Python 3" from the Microsoft Store.
echo Then start this file again.
echo.
pause
exit /b 1

:found
echo Installing the Python packages NaviLink uses
echo (serial port, icon next to the clock, mixer) ...
echo.
%PY% -m pip install --upgrade pyserial pystray pillow pycaw comtypes psutil
if errorlevel 1 (
  echo.
  echo The installation did not work, see the lines above.
  pause
  exit /b 1
)
rem what YouTube Music, Spotify and other apps play (Windows' media controls); not needed for the rest
%PY% -m pip install --upgrade winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Media.Control winrt-Windows.Storage.Streams || echo (not installed: the music screen then shows only what the browser extension reads)

rem pythonw.exe: Python without a console window
%PY% -c "import sys,os; p=os.path.join(os.path.dirname(sys.executable),'pythonw.exe'); print(p if os.path.exists(p) else sys.executable)" > "%TEMP%\navilink_pyw.txt"
set /p PYW=<"%TEMP%\navilink_pyw.txt"
del "%TEMP%\navilink_pyw.txt" >nul 2>nul

echo.
set "AUTO="
choice /c YN /m "Start NaviLink together with Windows (into the hidden icons)"
if not errorlevel 2 set "AUTO=--autostart"

start "" "%PYW%" "%~dp0NaviLink.pyw" --setup %AUTO%
echo.
echo NaviLink has started. Its icon is among the hidden icons next to the
echo clock (the arrow ^^). Shortcuts "NaviLink" are now in the Start menu and
echo on the desktop. This window can be closed.
echo.
pause
