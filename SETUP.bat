@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>&1
if errorlevel 1 goto fallback
for %%V in (3.10 3.11 3.12) do (
  py -%%V -V >nul 2>&1
  if not errorlevel 1 (
    py -%%V -m venv .venv
    goto install
  )
)
:fallback
python -m venv .venv
:install
if not exist ".venv\Scripts\python.exe" goto fail
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,12) else 1)"
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m ensurepip --upgrade
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --no-cache-dir -r requirements.txt
if errorlevel 1 goto fail
echo Setup complete. Run CONFIGURE_MYSQL.bat for MySQL, or RUN.bat for the quick start.
pause
exit /b 0
:fail
echo Setup failed. Check the error above, free disk space, and install 64-bit Python 3.10, 3.11 or 3.12.
pause
exit /b 1
