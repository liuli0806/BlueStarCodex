@echo off
setlocal
cd /d "%~dp0"
if not exist "app.py" (
  echo app.py not found. Keep this file in the assistant folder.
  pause
  exit /b 1
)

set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if exist "%PYW%" goto launch

set "PYW=C:\Users\admin\AppData\Local\Python\pythoncore-3.14-64\pythonw.exe"
if exist "%PYW%" goto launch

set "PYW=C:\Users\admin\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
if exist "%PYW%" goto launch

where pyw >nul 2>nul
if not errorlevel 1 goto launch_pyw

where pythonw >nul 2>nul
if not errorlevel 1 (
  set "PYW=pythonw"
  goto launch
)

echo Python was not found. Install Python 3.12+ and enable "Add Python to PATH".
pause
exit /b 1

:launch_pyw
start "" pyw -3.14 "app.py"
exit /b 0

:launch
start "" "%PYW%" "app.py"
exit /b 0
