@echo off
setlocal

REM Windows wrapper invoked by Task Scheduler.
REM Runs scripts/backup.sh via bash (Git for Windows or WSL bash, whichever is on PATH).
REM Logs stdout+stderr to backups\backup.log so a missed run is diagnosable.

cd /d "%~dp0\.."
if not exist "backups" mkdir backups

bash scripts/backup.sh >> "backups\backup.log" 2>&1
exit /b %ERRORLEVEL%
