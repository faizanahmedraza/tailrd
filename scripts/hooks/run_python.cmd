@echo off
REM Resolve the project venv Python on Windows when available, else mise, py -3, or python.
setlocal
set "HOOK_DIR=%~dp0"
for %%I in ("%HOOK_DIR%..\..") do set "REPO_ROOT=%%~fI"

if exist "%REPO_ROOT%\.venv\Scripts\python.exe" (
    "%REPO_ROOT%\.venv\Scripts\python.exe" %*
    exit /b %ERRORLEVEL%
)
where mise >nul 2>&1
if %ERRORLEVEL%==0 (
    mise exec -- python %*
    exit /b %ERRORLEVEL%
)
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 %*
    exit /b %ERRORLEVEL%
)
python %*
exit /b %ERRORLEVEL%
