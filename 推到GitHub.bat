@echo off
setlocal
cd /d "%~dp0"
git remote get-url origin >nul 2>&1
if not errorlevel 1 goto push
echo.
echo Paste the HTTPS URL of your empty GitHub repository.
echo Example: https://github.com/USERNAME/BlueStarCodex.git
echo.
set /p REPO_URL=URL: 
if "%REPO_URL%"=="" goto end
git remote add origin "%REPO_URL%"
:push
echo Pushing main. If a browser opens, sign in to GitHub and authorize.
git push -u origin main --tags
echo.
echo Exit code: %errorlevel%
:end
pause
