@echo off
setlocal
chcp 65001 >nul
set "CDIR=%~dp0"
set "ICON=%CDIR%cositas\cositas.ico"
rem Usa el .exe si ya lo compilaste; si no, el lanzador cositas.bat
set "TARGET=%CDIR%dist\cositas.exe"
if not exist "%TARGET%" set "TARGET=%CDIR%cositas.bat"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut($d+'\Cositas.lnk'); $s.TargetPath=$env:TARGET; $s.WorkingDirectory=$env:CDIR; $s.IconLocation=$env:ICON; $s.Description='Descarga y reproduce tu música'; $s.Save(); Write-Host ('Acceso directo creado en: '+$d+'\Cositas.lnk')"
if errorlevel 1 (
    echo No se pudo crear el acceso directo.
) else (
    echo Apunta a: %TARGET%
)
pause
endlocal
