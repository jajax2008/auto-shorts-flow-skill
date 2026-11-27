@echo off
setlocal EnableExtensions

REM ===========================================================================
REM  start_flow_browser.bat
REM  Launches Chrome with a dedicated persistent profile and the DevTools
REM  protocol on port 9222, then opens Google Flow.
REM
REM  Log in to Google ONCE in the window that opens. The profile lives in
REM  %USERPROFILE%\FlowBotProfile, so you stay signed in on every future run.
REM  Keep this window open while the agent generates images/videos.
REM ===========================================================================

set "PORT=9222"
set "PROFILE=%USERPROFILE%\FlowBotProfile"
set "START_URL=https://labs.google/fx/tools/flow"

echo.
echo  Auto Shorts Flow - Chrome CDP launcher
echo  --------------------------------------
echo  Port     : %PORT%
echo  Profile  : %PROFILE%
echo  Start URL: %START_URL%
echo.

REM --- Locate Chrome -----------------------------------------------------------
set "CHROME="

if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
)
if not defined CHROME if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" (
    set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
)
if not defined CHROME if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" (
    set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
)

if not defined CHROME (
    for /f "delims=" %%I in ('where chrome.exe 2^>nul') do (
        if not defined CHROME set "CHROME=%%I"
    )
)

if not defined CHROME (
    echo  [ERROR] Google Chrome was not found.
    echo          Install Chrome from https://www.google.com/chrome/ and run this again.
    echo.
    pause
    exit /b 1
)

echo  Chrome   : %CHROME%
echo.

REM --- Refuse to double-launch on the same profile -----------------------------
tasklist /FI "IMAGENAME eq chrome.exe" 2>nul | find /I "chrome.exe" >nul
if not errorlevel 1 (
    echo  [WARN] Chrome is already running.
    echo         If it was started with this profile, the debugging port may already be live.
    echo         Otherwise close ALL Chrome windows first, then run this file again.
    echo.
)

if not exist "%PROFILE%" (
    mkdir "%PROFILE%" 2>nul
)

REM --- Launch ------------------------------------------------------------------
echo  Starting Chrome with remote debugging on port %PORT% ...
start "" "%CHROME%" ^
  --remote-debugging-port=%PORT% ^
  --user-data-dir="%PROFILE%" ^
  --no-first-run ^
  --no-default-browser-check ^
  --disable-background-timer-throttling ^
  --disable-renderer-backgrounding ^
  --disable-backgrounding-occluded-windows ^
  "%START_URL%"

REM --- Wait for the port to answer ---------------------------------------------
echo  Waiting for the DevTools endpoint ...
set /a TRIES=0

:WAIT
set /a TRIES+=1
>nul 2>&1 (
    powershell -NoProfile -Command "try { (Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 'http://localhost:%PORT%/json/version').StatusCode } catch { exit 1 }"
)
if not errorlevel 1 goto READY
if %TRIES% GEQ 20 goto TIMEOUT
>nul 2>&1 timeout /t 1 /nobreak
goto WAIT

:READY
echo.
echo  [OK] Chrome DevTools is live at http://localhost:%PORT%
echo.
echo  Next steps:
echo    1. Log in to Google in the Chrome window that just opened.
echo    2. Make sure Google Flow is open and your credit balance is visible.
echo    3. Leave this window open and let the agent drive the browser.
echo.
echo  Check the port any time with:
echo    curl http://localhost:%PORT%/json/version
echo.
pause
exit /b 0

:TIMEOUT
echo.
echo  [WARN] Chrome started but port %PORT% did not answer within 20 seconds.
echo         - Close every Chrome window, then run this file again.
echo         - Check that no other program is using port %PORT%:
echo             netstat -ano ^| findstr :%PORT%
echo         - Try deleting the profile folder if it is locked:
echo             %PROFILE%
echo.
pause
exit /b 1
