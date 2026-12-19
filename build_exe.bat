@echo off
rem Build dist\PreciseMacro.exe on Windows. Needs Python 3.10+ on PATH.
setlocal
cd /d "%~dp0"
py -m pip install -r requirements.txt pyinstaller
if errorlevel 1 exit /b 1
py -m PyInstaller --noconfirm --clean PreciseMacro.spec
if errorlevel 1 exit /b 1
echo.
echo Built: %cd%\dist\PreciseMacro.exe
endlocal
