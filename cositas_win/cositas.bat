@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m cositas %*
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo No encontre Python. Instalalo desde https://www.python.org/downloads/ ^(marca "Add Python to PATH"^).
        pause
        exit /b 1
    )
    python -m cositas %*
)
endlocal
