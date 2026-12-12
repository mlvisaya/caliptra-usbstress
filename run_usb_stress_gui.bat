@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 exit /b 1
py -3 "%~dp0usb_stress_gui.py"
set "result=%errorlevel%"
if not "%result%"=="0" (
    echo.
    echo USB stress GUI exited with error %result%.
    echo Install Python 3 with Tkinter and the dependencies listed in README.md.
    pause
)
popd
exit /b %result%
