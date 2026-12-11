@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")

echo [1/3] Instalando PyInstaller...
%PY% -m pip install --upgrade pyinstaller
if errorlevel 1 goto :fail

echo [2/3] Compilando cositas.exe (con icono)...
%PY% -m PyInstaller --noconfirm --clean --onefile --console --name cositas ^
    --icon "cositas\cositas.ico" ^
    --add-data "cositas\cositas.ico;cositas" ^
    cositas_exe.py
if errorlevel 1 goto :fail

echo [3/3] Listo: dist\cositas.exe
echo Puedes copiar ese archivo donde quieras (no necesita Python instalado).
echo Para crear un acceso directo con el icono en el escritorio, ejecuta crear_acceso_directo.bat
pause
exit /b 0

:fail
echo.
echo Hubo un error. Revisa los mensajes de arriba.
pause
exit /b 1
