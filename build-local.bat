@echo off
REM ============================================================================
REM  Build the Invisible Friend executable locally, after the same checks the
REM  release runs.
REM
REM  Mirrors .github/workflows/release.yml:
REM    1. Checks the interpreter (warns unless it is 64-bit Python 3.12)
REM    2. Reads the version from pyproject.toml
REM    3. ruff check .
REM    4. pytest
REM    5. One-file build -> dist\InvisibleFriend.exe
REM    6. One-dir build  -> dist\InvisibleFriend\
REM    7. Zips the one-dir -> dist\InvisibleFriend-v<version>-onedir.zip
REM
REM  When lint or tests fail nothing is built: the release would refuse it too.
REM  Needs the build tools once: pip install -e ".[dev,build]"
REM
REM  Usage:
REM    build-local.bat                  checks, then builds both artifacts
REM    build-local.bat --one-file       only the one-file .exe
REM    build-local.bat --skip-checks    no lint and no tests (quick iterations)
REM
REM  The PyInstaller flags must match PYI_COMMON in .github/workflows/release.yml
REM  and build-local.ps1 / build-local.sh
REM ============================================================================

setlocal EnableDelayedExpansion

REM Always run from the project root, wherever the script is called from
cd /d "%~dp0"

set "APP_NAME=InvisibleFriend"
set "ENTRY=gui.py"
set "SKIP_CHECKS="
set "ONE_FILE_ONLY="

:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="--skip-checks" set "SKIP_CHECKS=1" & shift & goto parse_args
if /i "%~1"=="--one-file"    set "ONE_FILE_ONLY=1" & shift & goto parse_args
if /i "%~1"=="-h"            goto show_help
if /i "%~1"=="--help"        goto show_help
echo   X   Unknown option: %~1
echo       Use --skip-checks, --one-file or --help
exit /b 1

:show_help
echo Usage: build-local.bat [--skip-checks] [--one-file]
echo.
echo   --skip-checks   Skip lint and tests (the release would run them)
echo   --one-file      Build only the .exe, without the one-dir + zip
exit /b 0

:args_done

set "PYI_COMMON=--noconfirm --clean --windowed --name %APP_NAME% --paths src"
set "PYI_COMMON=%PYI_COMMON% --add-data src/invisible_friend/locales;invisible_friend/locales"
set "PYI_COMMON=%PYI_COMMON% --exclude-module PyInstaller --exclude-module pytest --exclude-module setuptools"
set "PYI_COMMON=%PYI_COMMON% --exclude-module numpy --exclude-module matplotlib --exclude-module pandas"
set "PYI_COMMON=%PYI_COMMON% --exclude-module scipy --exclude-module PyQt5 --exclude-module PyQt6"
set "PYI_COMMON=%PYI_COMMON% --exclude-module PySide2 --exclude-module PySide6 --exclude-module IPython"
set "PYI_COMMON=%PYI_COMMON% --exclude-module jupyter --exclude-module notebook"

:: The executable's icon: PyInstaller wants a .ico on Windows. Optional, skipped if missing.
if exist "assets\icon.ico" set "PYI_COMMON=%PYI_COMMON% --icon assets\icon.ico"

set "TOTAL=5"
if defined SKIP_CHECKS set /a TOTAL-=2
if defined ONE_FILE_ONLY set /a TOTAL-=1
set "STEP=0"

echo.
echo === Local build: %APP_NAME% ===
echo Mirrors .github/workflows/release.yml

REM --- 1. Interpreter ---------------------------------------------------------
set /a STEP+=1
echo.
echo [%STEP%/%TOTAL%] Checking the Python interpreter

for /f "delims=" %%v in ('python -c "import sys;print(sys.version.split()[0])" 2^>nul') do set "PY_VERSION=%%v"
for /f "delims=" %%a in ('python -c "import platform;print(platform.architecture()[0])" 2^>nul') do set "PY_ARCH=%%a"

if not defined PY_VERSION (
    echo   X   Python was not found in the PATH.
    echo       Activate the virtual environment: .venv\Scripts\activate.bat
    exit /b 1
)
echo       Python %PY_VERSION% %PY_ARCH%

echo %PY_VERSION% | findstr /b "3.12" >nul
if errorlevel 1 echo   !   The release is built with Python 3.12; this binary may differ from the published one.
if not "%PY_ARCH%"=="64bit" echo   !   The release is 64-bit; this interpreter will produce a %PY_ARCH% .exe.

python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo   X   PyInstaller is not installed. Install the build tools once:
    echo         pip install -e ".[dev,build]"
    exit /b 1
)

for /f "delims=" %%p in ('python -c "import tomllib,pathlib;print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])" 2^>nul') do set "VERSION=%%p"
if not defined VERSION (
    echo   X   Could not read the version from pyproject.toml
    exit /b 1
)
echo       Project version: %VERSION%

REM --- 2 and 3. Checks --------------------------------------------------------
if defined SKIP_CHECKS (
    echo.
    REM '!' is escaped twice: EnableDelayedExpansion reads it inside a block
    echo   ^^!   --skip-checks: lint and tests skipped ^(the release would run them^)
    goto build
)

set /a STEP+=1
echo.
echo [%STEP%/%TOTAL%] Lint ^(ruff check .^)
python -m ruff check .
if errorlevel 1 (
    echo.
    echo   X   Lint failed.
    echo       Build cancelled: the release would reject these changes.
    echo       ^(use --skip-checks to build the executable anyway^)
    exit /b 1
)
echo   OK  No lint errors

set /a STEP+=1
echo.
echo [%STEP%/%TOTAL%] Tests ^(pytest^)
python -m pytest -q
if errorlevel 1 (
    echo.
    echo   X   Tests failed.
    echo       Build cancelled: the release would reject these changes.
    echo       ^(use --skip-checks to build the executable anyway^)
    exit /b 1
)
echo   OK  Suite green

:build
REM Start clean, so the result never mixes leftovers of an earlier build
if exist dist rmdir /s /q dist 2>nul
if exist build rmdir /s /q build 2>nul
if exist dist (
    echo   X   dist\ could not be emptied: a file is in use.
    echo       Close %APP_NAME%.exe if it is open and run the script again.
    exit /b 1
)

REM --- 4. One-file build ------------------------------------------------------
set /a STEP+=1
echo.
echo [%STEP%/%TOTAL%] Building the one-file executable
python -m PyInstaller %PYI_COMMON% --onefile %ENTRY% >nul 2>&1
if errorlevel 1 (
    echo   X   PyInstaller failed in the one-file build.
    echo       Run it without the redirection to see why:
    echo         python -m PyInstaller %PYI_COMMON% --onefile %ENTRY%
    exit /b 1
)
if not exist "dist\%APP_NAME%.exe" (
    echo   X   dist\%APP_NAME%.exe was not produced
    exit /b 1
)
echo   OK  dist\%APP_NAME%.exe

REM --- 5. One-dir build + zip -------------------------------------------------
if defined ONE_FILE_ONLY goto summary

REM Set the one-file aside: both builds use dist\ and the second would overwrite it
move /y "dist\%APP_NAME%.exe" "%TEMP%\%APP_NAME%-onefile.exe" >nul
if exist dist rmdir /s /q dist
if exist build rmdir /s /q build

set /a STEP+=1
echo.
echo [%STEP%/%TOTAL%] Building the one-dir executable + zip
python -m PyInstaller %PYI_COMMON% --onedir %ENTRY% >nul 2>&1
if errorlevel 1 (
    echo   X   PyInstaller failed in the one-dir build.
    exit /b 1
)

powershell -NoProfile -Command "Compress-Archive -Path 'dist\%APP_NAME%\*' -DestinationPath 'dist\%APP_NAME%-v%VERSION%-onedir.zip' -Force"
if errorlevel 1 (
    echo   X   Zipping the one-dir build failed.
    exit /b 1
)
echo   OK  dist\%APP_NAME%-v%VERSION%-onedir.zip

REM Put the one-file back next to the zip
move /y "%TEMP%\%APP_NAME%-onefile.exe" "dist\%APP_NAME%.exe" >nul

:summary
if exist build rmdir /s /q build
if exist "%APP_NAME%.spec" del /q "%APP_NAME%.spec"

echo.
echo === Done ===
dir /b dist
echo.
echo Try it with:
echo   dist\%APP_NAME%.exe
echo.
echo The app keeps its data in %%APPDATA%%\%APP_NAME% and %%LOCALAPPDATA%%\%APP_NAME%, not next to the .exe.
echo dist\ and build\ are in .gitignore: they are never committed.
echo.

endlocal
exit /b 0
