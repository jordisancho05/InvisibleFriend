@echo off
rem =============================================================================
rem  Open Invisible Friend on Windows with a double click.
rem
rem  Finds Python 3.11 or higher (and offers to install it when there is none),
rem  then scripts\launch.py prepares the app the first time and opens the window.
rem  Linux and macOS: run.sh / run.command
rem =============================================================================
setlocal
title Invisible Friend
cd /d "%~dp0"

if not exist "scripts\launch.py" goto :incomplete

call :find_python
if defined PY goto :launch

echo.
echo   Invisible Friend needs Python 3.11 or higher, and it was not found.
echo.
where winget >nul 2>nul
if errorlevel 1 goto :no_python
choice /c YN /m "  Install Python 3.12 now, only for your user"
if errorlevel 2 goto :no_python
call winget install --id Python.Python.3.12 -e --source winget --scope user
call :find_python
if not defined PY goto :no_python

:launch
%PY% scripts\launch.py
if errorlevel 1 goto :failed
exit /b 0

:incomplete
echo.
echo   X   Some files are missing. If you opened this from inside the .zip,
echo       extract all of it to a folder first and open run.bat from there.
goto :failed

:no_python
echo.
echo   X   Install Python from https://www.python.org/downloads/ and open run.bat again.

:failed
echo.
pause
exit /b 1

rem --- Subroutines ---------------------------------------------------------------

rem Sets PY to the first Python that works. A fresh install is not in this window's
rem PATH yet, so its usual folders are searched too.
:find_python
set "PY="
call :try py -3
call :try python
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :try "%%~D\python.exe"
for /d %%D in ("%ProgramFiles%\Python3*") do call :try "%%~D\python.exe"
exit /b 0

rem The "python" that Windows ships only opens the Microsoft Store: it fails here.
:try
if defined PY exit /b 0
%* -c "import sys, ensurepip, tkinter, venv; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if %errorlevel% equ 0 set PY=%*
exit /b 0
