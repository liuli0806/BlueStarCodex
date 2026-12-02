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
echo Scanning Japanese codex page 1 into _tmp\jp_scan (isolated).
echo Leave the game on the total codex page 1. Do not move the mouse.
echo.
start "" ".venv\Scripts\pythonw.exe" "jp_scan_page.py"
echo Scan started; waiting for result...
for /l %%i in (1,1,150) do (
  if exist "_tmp\jp_scan\result.json" goto done
  if exist "_tmp\jp_scan\scan.log" findstr /C:"FINAL_DONE" "_tmp\jp_scan\scan.log" >nul && goto done
  timeout /t 1 /nobreak >nul
)
:done
echo.
type "_tmp\jp_scan\scan.log" 2>nul
echo.
pause
