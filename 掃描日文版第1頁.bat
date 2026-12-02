@echo off
setlocal
cd /d "%~dp0"
net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Requesting administrator permission...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
if not exist ".venv\Scripts\python.exe" (
  echo .venv not found. Install requirements first.
  pause
  exit /b 1
)
echo Scanning Japanese codex page 1 into _tmp\jp_scan (isolated).
echo Do not move the mouse or switch windows.
".venv\Scripts\python.exe" "jp_scan_page.py"
echo.
type "_tmp\jp_scan\scan.log" 2>nul
echo.
pause
