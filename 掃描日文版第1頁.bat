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
if exist "_tmp\jp_scan\result.json" del /q "_tmp\jp_scan\result.json"
if exist "_tmp\jp_scan\scan.log" del /q "_tmp\jp_scan\scan.log"
echo Starting Japanese codex page-1 scan in the background...
echo The game window will stay in front. This window will close.
start "" ".venv\Scripts\pythonw.exe" "jp_scan_page.py"
exit /b 0
