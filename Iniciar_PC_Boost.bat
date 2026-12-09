@echo off
cd /d "%~dp0"
if exist "%~dp0dist\PC_Boost.exe" (
    start "" "%~dp0dist\PC_Boost.exe"
    exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0app.py"
) else (
    start "" python "%~dp0app.py"
)
