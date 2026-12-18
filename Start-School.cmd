@echo off
setlocal
cd /d "%~dp0"
if "%SCHOOL_PORT%"=="" set "SCHOOL_PORT=8000"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" if exist "..\..\.venv\Scripts\python.exe" set "PY=..\..\.venv\Scripts\python.exe"
if exist "%PY%" goto ready
where py >nul 2>nul || (echo Install Python 3.11 or later from python.org, then run this file again. & pause & exit /b 1)
py -m venv .venv || goto failed
:ready
"%PY%" -c "import django, axes, whitenoise, PIL, dotenv, reportlab" 2>nul || "%PY%" -m pip install -r requirements.txt || goto failed
"%PY%" manage.py backup_school --before-update || goto failed
"%PY%" manage.py migrate --noinput || goto failed
if not "%SCHOOL_PRODUCTION%"=="1" "%PY%" manage.py seed_school_demo || goto failed
echo.
echo Website:  http://127.0.0.1:%SCHOOL_PORT%/
echo Office:   http://127.0.0.1:%SCHOOL_PORT%/office/
echo Portal:   http://127.0.0.1:%SCHOOL_PORT%/portal/
echo Demo sign-in details: data\demo-access.txt
echo Press Ctrl+C here to stop.
"%PY%" -u manage.py runserver 127.0.0.1:%SCHOOL_PORT% --noreload
if errorlevel 1 pause
exit /b
:failed
echo Startup failed. Review the error above.
pause
exit /b 1
