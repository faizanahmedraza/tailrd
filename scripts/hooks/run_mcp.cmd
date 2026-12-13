@echo off
REM Launch Tailrd's privacy-guarded MCP stdio server from the repository root on Windows.
setlocal
set "HOOK_DIR=%~dp0"
for %%I in ("%HOOK_DIR%..\..") do set "REPO_ROOT=%%~fI"
cd /d "%REPO_ROOT%"

if exist "%REPO_ROOT%\.venv\Scripts\tailrd.exe" (
    "%REPO_ROOT%\.venv\Scripts\tailrd.exe" mcp
    exit /b %ERRORLEVEL%
)
where mise >nul 2>&1
if %ERRORLEVEL%==0 (
    mise exec -- tailrd mcp
    exit /b %ERRORLEVEL%
)
tailrd mcp
exit /b %ERRORLEVEL%
