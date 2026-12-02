@echo off
setlocal
cd /d "%~dp0"
whoami /groups | findstr /C:"S-1-16-12288" >nul
if errorlevel 1 (
  echo.
  echo This test needs administrator rights.
  echo Close this window, right-click this BAT, then choose
  echo "Run as administrator".
  echo.
  pause
  exit /b 1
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
