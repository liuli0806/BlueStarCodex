@echo off
setlocal
cd /d "%~dp0"
net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Requesting administrator permission...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
echo Running full extreme-speed scan...
echo Do not move the mouse or switch windows.
echo Log: _tmp\full_turbo\full.log
echo.
"C:\Users\admin\AppData\Local\Python\pythoncore-3.14-64\python.exe" "full_turbo_scan.py"
echo.
echo Scan process ended. Log:
type "_tmp\full_turbo\full.log"
echo.
pause
