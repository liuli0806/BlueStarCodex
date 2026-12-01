@echo off
setlocal
cd /d "%~dp0"
echo.
echo Paste the HTTPS URL of your empty GitHub repository.
echo Example: https://github.com/USERNAME/BlueStarCodex.git
echo.
set /p REPO_URL=URL: 
if "%REPO_URL%"=="" goto :end
git remote remove origin >nul 2>&1
git remote add origin "%REPO_URL%"
echo.
echo Pushing main. If a browser opens, sign in to GitHub and authorize.
echo.
git push -u origin main
echo.
echo Exit code: %errorlevel%
echo.
:end
pause
