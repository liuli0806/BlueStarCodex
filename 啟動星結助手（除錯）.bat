@echo off
setlocal
cd /d "%~dp0"
echo Debug mode: errors stay in this window.
echo.
set "PY=C:\Users\admin\AppData\Local\Python\pythoncore-3.14-64\python.exe"
if exist "%PY%" goto run
set "PY=C:\Users\admin\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if exist "%PY%" goto run
set "PY=python"
:run
"%PY%" "app.py"
echo.
echo Program exited. Press any key to close.
pause >nul
