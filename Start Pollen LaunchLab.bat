@echo off
rem Double-click this file on Windows to start Pollen LaunchLab.
setlocal DisableDelayedExpansion
title Pollen LaunchLab
pushd "%~dp0"
if errorlevel 1 goto nofolder
if not exist "start.py" goto misplaced

set "CHECK=import sys, venv; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 15))"
py -c "%CHECK%" >nul 2>nul && set "RUN=py" && goto start
for %%V in (3.15 3.14 3.13 3.12) do (
  py -%%V -c "%CHECK%" >nul 2>nul && set "RUN=py -%%V" && goto start
)
python -c "%CHECK%" >nul 2>nul && set "RUN=python" && goto start
goto nopython

:start
%RUN% start.py
if errorlevel 1 goto failed
popd
exit /b 0

:nopython
echo Pollen LaunchLab needs Python, a free program. A version from 3.12 to 3.15 was not found on this computer.
echo.
echo   1. Open this page in your browser:  https://www.python.org/downloads/windows/
echo   2. Download the "Windows installer (64-bit)" for Python 3.15. Version 3.12 or newer also works.
echo   3. Open the downloaded file, tick "Add python.exe to PATH", then choose "Install Now".
echo   4. Double-click "Start Pollen LaunchLab" again.
goto failed

:misplaced
echo This file must stay in the Pollen LaunchLab folder, next to start.py and app.py.
echo If you opened it inside a ZIP file, choose "Extract All" first.
goto failed

:nofolder
echo The app's folder could not be opened.

:failed
echo.
echo Press any key to close this window.
pause >nul
exit /b 1
