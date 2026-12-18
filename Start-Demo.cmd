@echo off
setlocal
cd /d "%~dp0"
rem The demo school lives in the demo-data folder. It never touches the school's own records in the data folder.
set "SCHOOL_DEMO=1"
set "SCHOOL_PRODUCTION="
set "DATA_DIR="
set "DATABASE_URL="
set "S3_BUCKET="
if "%SCHOOL_PORT%"=="" set "SCHOOL_PORT=8010"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" if exist "..\..\.venv\Scripts\python.exe" set "PY=..\..\.venv\Scripts\python.exe"
if exist "%PY%" goto ready
where py >nul 2>nul || (echo Install Python 3.11 or later from python.org, then run this file again. & pause & exit /b 1)
py -m venv .venv || goto failed
:ready
"%PY%" -c "import django, axes, whitenoise, PIL, dotenv, reportlab" 2>nul || "%PY%" -m pip install -r requirements.txt || goto failed
"%PY%" manage.py backup_school --before-update || goto failed
"%PY%" manage.py migrate --noinput || goto failed
echo Preparing the demo school. The first time takes about a minute.
"%PY%" manage.py seed_demo_school || goto failed
echo.
echo DEMO SCHOOL: every person and record is fictional.
echo Website:  http://127.0.0.1:%SCHOOL_PORT%/
echo Sign in:  http://127.0.0.1:%SCHOOL_PORT%/portal/login/
echo Sign-in details: demo-data\DEMO-LOGINS.txt
echo Press Ctrl+C here to stop.
"%PY%" -u manage.py runserver 127.0.0.1:%SCHOOL_PORT% --noreload
if errorlevel 1 pause
exit /b
:failed
echo Startup failed. Review the error above.
pause
exit /b 1
