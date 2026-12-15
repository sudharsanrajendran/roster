@echo off
setlocal EnableExtensions
title Universal Roster Automation - Launcher
rem ---------------------------------------------------------------------------------------------
rem  Starts the FastAPI backend (http://127.0.0.1:8000) and the React frontend (http://localhost:5173)
rem  in two windows and opens the application in the default browser. Close those windows to stop it.
rem ---------------------------------------------------------------------------------------------
set "ROOT=%~dp0"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"
set "PY=%BACKEND%\.venv\Scripts\python.exe"
set "APP_URL=http://localhost:5173"
set "API_URL=http://127.0.0.1:8000"

echo.
echo  ===============================================
echo   Universal Roster Automation - starting up
echo  ===============================================
echo.

rem ---- 1. tools --------------------------------------------------------------------------------
where curl.exe >nul 2>&1 || (echo [ERROR] curl.exe was not found. Windows 10 or later is required. & goto :fail)
where node >nul 2>&1 || (echo [ERROR] Node.js was not found. Install Node.js 18 or later from https://nodejs.org and run this file again. & goto :fail)

rem ---- 2. Python environment (created once; needs internet the first time only) --------------
if not exist "%PY%" (
    echo [SETUP] Creating the Python environment - first start only...
    set "SYSPY="
    where py >nul 2>&1 && set "SYSPY=py -3"
    if not defined SYSPY ( where python >nul 2>&1 && set "SYSPY=python" )
    if not defined SYSPY (echo [ERROR] Python 3.10+ was not found. Install it from https://www.python.org and run this file again. & goto :fail)
    call %%SYSPY%% -m venv "%BACKEND%\.venv" || (echo [ERROR] Could not create the Python environment. & goto :fail)
    "%PY%" -m pip install --disable-pip-version-check -q -r "%BACKEND%\requirements.txt" || (echo [ERROR] Installing the Python packages failed. Check the internet connection and try again. & goto :fail)
)

rem ---- 3. frontend packages (installed once; needs internet the first time only) ---------------
if not exist "%FRONTEND%\node_modules" (
    echo [SETUP] Installing the frontend packages - first start only...
    pushd "%FRONTEND%"
    call npm install --no-fund --no-audit || (popd & echo [ERROR] npm install failed. Check the internet connection and try again. & goto :fail)
    popd
)

rem ---- 4. ports: free, or already serving this application (then it is reused) ------------------
set "BACKEND_RUNNING=0"
set "FRONTEND_RUNNING=0"
netstat -ano -p tcp | findstr /R /C:":8000 .*LISTENING" >nul && (
    curl.exe -s -f -o nul "%API_URL%/api/health" && (
        set "BACKEND_RUNNING=1"
        echo [ OK ] The backend is already running on %API_URL% - reusing it.
    ) || (
        echo [ERROR] Port 8000 is used by another program. Close it and run this file again.
        goto :fail
    )
)
netstat -ano -p tcp | findstr /R /C:":5173 .*LISTENING" >nul && (
    curl.exe -s -f -o nul "%APP_URL%" && (
        set "FRONTEND_RUNNING=1"
        echo [ OK ] The web application is already running on %APP_URL% - reusing it.
    ) || (
        echo [ERROR] Port 5173 is used by another program. Close it and run this file again.
        goto :fail
    )
)

rem ---- 5. is the frontend build tool allowed by Windows Application Control? -------------------
set "FRONTEND_OK=1"
pushd "%FRONTEND%"
node -e "require('rollup/dist/native.js')" >"%TEMP%\roster_rollup_check.txt" 2>&1 || set "FRONTEND_OK=0"
popd
if "%FRONTEND_OK%"=="0" (
    findstr /I /C:"Application Control" "%TEMP%\roster_rollup_check.txt" >nul && set "FRONTEND_OK=AC"
)

rem ---- 6. backend --------------------------------------------------------------------------------
if "%BACKEND_RUNNING%"=="1" goto :backend_up
echo [START] Backend API on %API_URL% ...
start "Roster Automation - Backend (port 8000)" /D "%BACKEND%" "%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
set /a WAITED=0
:wait_backend
curl.exe -s -f -o nul "%API_URL%/api/health" && goto :backend_up
set /a WAITED+=1
if %WAITED% GEQ 60 (echo [ERROR] The backend did not start within 60 seconds. See the "Backend" window for the error. & goto :fail)
ping -n 2 127.0.0.1 >nul
goto :wait_backend
:backend_up
echo [ OK ] Backend is running.  API documentation: %API_URL%/docs

if "%FRONTEND_RUNNING%"=="1" goto :frontend_up
if "%FRONTEND_OK%"=="AC" goto :blocked
if "%FRONTEND_OK%"=="0" (
    echo [ERROR] The frontend build tool could not be loaded:
    type "%TEMP%\roster_rollup_check.txt"
    echo         Try deleting the folder "%FRONTEND%\node_modules" and run this file again.
    goto :fail
)

rem ---- 7. frontend -------------------------------------------------------------------------------
echo [START] Web application on %APP_URL% ...
start "Roster Automation - Frontend (port 5173)" /D "%FRONTEND%" cmd /k npm run dev
set /a WAITED=0
:wait_frontend
curl.exe -s -f -o nul "%APP_URL%" && goto :frontend_up
set /a WAITED+=1
if %WAITED% GEQ 90 (echo [ERROR] The web application did not start within 90 seconds. See the "Frontend" window for the error. & goto :fail)
ping -n 2 127.0.0.1 >nul
goto :wait_frontend
:frontend_up
echo [ OK ] Web application is running.
echo.
echo   Application : %APP_URL%
echo   Backend API : %API_URL%
echo   API docs    : %API_URL%/docs
echo.
echo   To stop the application, close the "Backend" and "Frontend" windows
echo   (or the program that was already serving it).
start "" "%APP_URL%"
ping -n 9 127.0.0.1 >nul
exit /b 0

:blocked
echo.
echo  [BLOCKED] Windows Application Control blocked a file the web interface needs:
echo            %FRONTEND%\node_modules\@rollup\rollup-win32-x64-msvc\rollup.win32-x64-msvc.node
echo.
echo  This launcher does NOT try to work around company security policy.
echo  Ask your IT / security team to allow the Node.js build tools Rollup and esbuild
echo  (signed npm packages @rollup/rollup-win32-x64-msvc and @esbuild/win32-x64) for this folder,
echo  preferably by publisher/signature rather than by file path.
echo.
echo  Until then the backend is running and can be used through the API documentation page,
echo  which is opening now: %API_URL%/docs
start "" "%API_URL%/docs"
pause
exit /b 2

:fail
echo.
echo  Startup stopped. Fix the problem above and run start_application.bat again.
pause
exit /b 1
