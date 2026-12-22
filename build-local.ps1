<#
.SYNOPSIS
    Build the Invisible Friend executable locally, after the same checks the release runs.

.DESCRIPTION
    Mirrors .github/workflows/release.yml step by step:
      1. Checks the interpreter (warns unless it is 64-bit Python 3.12, like the release)
      2. Reads the version from pyproject.toml
      3. ruff check .
      4. pytest
      5. One-file build -> dist\InvisibleFriend.exe
      6. One-dir build  -> dist\InvisibleFriend\
      7. Zips the one-dir -> dist\InvisibleFriend-v<version>-onedir.zip

    When lint or tests fail nothing is built: the release would refuse it too.
    Needs the build tools once: pip install -e ".[dev,build]"

.PARAMETER SkipChecks
    Skip lint and tests and build straight away. For quick iterations; not what the release does.

.PARAMETER OneFileOnly
    Build only the one-file .exe, without the one-dir and its zip. About twice as fast.

.EXAMPLE
    .\build-local.ps1
    Checks, then builds both artifacts in dist\

.EXAMPLE
    .\build-local.ps1 -SkipChecks -OneFileOnly
    Just the .exe, no checks
#>
[CmdletBinding()]
param(
    [switch]$SkipChecks,
    [switch]$OneFileOnly
)

# PyInstaller writes its progress to stderr. With ErrorActionPreference='Stop', PowerShell 5.1
# turns those lines into NativeCommandError and aborts a build that is going fine, so the
# external tools run under 'Continue' and $LASTEXITCODE is checked by hand.
$ErrorActionPreference = 'Continue'

# Always run from the project root, wherever the script is called from.
Set-Location $PSScriptRoot

$AppName = "InvisibleFriend"
$Entry = "gui.py"

# --- PyInstaller flags: keep them in step with PYI_COMMON in .github/workflows/release.yml ---
$PyiCommon = @(
    '--noconfirm', '--clean', '--windowed'
    '--name', $AppName
    '--paths', 'src'
    '--add-data', 'src/invisible_friend/locales;invisible_friend/locales'
    '--exclude-module', 'PyInstaller'
    '--exclude-module', 'pytest'
    '--exclude-module', 'setuptools'
    '--exclude-module', 'numpy'
    '--exclude-module', 'matplotlib'
    '--exclude-module', 'pandas'
    '--exclude-module', 'scipy'
    '--exclude-module', 'PyQt5'
    '--exclude-module', 'PyQt6'
    '--exclude-module', 'PySide2'
    '--exclude-module', 'PySide6'
    '--exclude-module', 'IPython'
    '--exclude-module', 'jupyter'
    '--exclude-module', 'notebook'
)

# The executable's icon. PyInstaller wants a .ico on Windows; without it the build still
# works with the generic icon. Regenerate it with: python scripts\make_icon.py
if (Test-Path "assets\icon.ico") {
    $PyiCommon += @('--icon', 'assets\icon.ico')
}

function Write-Step($n, $total, $text) {
    Write-Host ""
    Write-Host "[$n/$total] $text" -ForegroundColor Cyan
}

function Write-Ok($text)   { Write-Host "  OK  $text" -ForegroundColor Green }
function Write-Warn($text) { Write-Host "  !   $text" -ForegroundColor Yellow }

function Stop-Build($text) {
    Write-Host ""
    Write-Host "  X   $text" -ForegroundColor Red
    Write-Host "      Build cancelled: the release would reject these changes." -ForegroundColor Red
    Write-Host "      (use -SkipChecks to build the executable anyway)" -ForegroundColor DarkGray
    exit 1
}

# PyInstaller is very verbose: its output is captured and shown only when the build fails.
function Invoke-PyInstaller($extraArgs, $failureMessage) {
    $log = & python -m PyInstaller @PyiCommon @extraArgs $Entry 2>&1
    if ($LASTEXITCODE -ne 0) {
        $log | Select-Object -Last 30 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray }
        Stop-Build $failureMessage
    }
}

$total = if ($SkipChecks) { 3 } else { 5 }
if ($OneFileOnly) { $total -= 1 }
$step = 0

Write-Host ""
Write-Host "=== Local build: $AppName ===" -ForegroundColor White
Write-Host "Mirrors .github/workflows/release.yml" -ForegroundColor DarkGray

# --- 1. Interpreter ----------------------------------------------------------------------
$step++
Write-Step $step $total "Checking the Python interpreter"

$pyInfo = python -c "import sys,platform; print(sys.version.split()[0]); print(platform.architecture()[0])"
if ($LASTEXITCODE -ne 0) {
    Write-Host "  X   Python was not found. Activate the virtual environment: .venv\Scripts\Activate.ps1" -ForegroundColor Red
    exit 1
}
$pyVersion = $pyInfo[0]
$pyArch = $pyInfo[1]
Write-Host "      Python $pyVersion $pyArch"

if (-not $pyVersion.StartsWith("3.12")) {
    Write-Warn "The release is built with Python 3.12; this binary may differ from the published one."
}
if ($pyArch -ne "64bit") {
    Write-Warn "The release is 64-bit; this interpreter will produce a $pyArch .exe."
}

& python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  X   PyInstaller is not installed. Install the build tools once:" -ForegroundColor Red
    Write-Host "        pip install -e `".[dev,build]`"" -ForegroundColor Cyan
    exit 1
}

# The version comes from pyproject.toml, its single source of truth (as in the workflow).
$version = python -c "import tomllib,pathlib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])"
Write-Host "      Project version: $version"

# --- 2 and 3. Checks ---------------------------------------------------------------------
if (-not $SkipChecks) {
    $step++
    Write-Step $step $total "Lint (ruff check .)"
    $lintLog = & python -m ruff check . 2>&1
    if ($LASTEXITCODE -ne 0) {
        $lintLog | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray }
        Stop-Build "Lint failed."
    }
    Write-Ok "No lint errors"

    $step++
    Write-Step $step $total "Tests (pytest)"
    $testLog = & python -m pytest -q 2>&1
    if ($LASTEXITCODE -ne 0) {
        $testLog | Select-Object -Last 30 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray }
        Stop-Build "Tests failed."
    }
    $summary = ($testLog | Select-String -Pattern "passed|failed" | Select-Object -Last 1)
    Write-Ok "Suite green$(if ($summary) { " ($($summary.ToString().Trim()))" })"
} else {
    Write-Host ""
    Write-Warn "-SkipChecks: lint and tests skipped (the release would run them)"
}

# Start clean, so the result never mixes leftovers of an earlier build.
Remove-Item -Recurse -Force dist, build -ErrorAction SilentlyContinue
if (Test-Path dist) {
    Write-Host ""
    Write-Host "  X   dist\ could not be emptied: a file is in use." -ForegroundColor Red
    Write-Host "      Close $AppName.exe if it is open and run the script again." -ForegroundColor Red
    exit 1
}

# --- 4. One-file build -------------------------------------------------------------------
$step++
Write-Step $step $total "Building the one-file executable"
Invoke-PyInstaller @('--onefile') "PyInstaller failed in the one-file build."

$exePath = Join-Path "dist" "$AppName.exe"
if (-not (Test-Path $exePath)) { Stop-Build "$exePath was not produced" }
$exeSize = [math]::Round((Get-Item $exePath).Length / 1MB, 1)
Write-Ok "$exePath ($exeSize MB)"

# --- 5. One-dir build + zip --------------------------------------------------------------
if (-not $OneFileOnly) {
    # Set the one-file aside: both builds use dist\ and the second would overwrite it.
    $exeKeep = Join-Path $env:TEMP "$AppName-onefile.exe"
    Move-Item $exePath $exeKeep -Force
    Remove-Item -Recurse -Force dist, build -ErrorAction SilentlyContinue

    $step++
    Write-Step $step $total "Building the one-dir executable + zip"
    Invoke-PyInstaller @('--onedir') "PyInstaller failed in the one-dir build."

    $zipPath = Join-Path "dist" "$AppName-v$version-onedir.zip"
    Compress-Archive -Path "dist\$AppName\*" -DestinationPath $zipPath -Force
    $zipSize = [math]::Round((Get-Item $zipPath).Length / 1MB, 1)
    Write-Ok "$zipPath ($zipSize MB)"

    # Put the one-file back next to the zip.
    Move-Item $exeKeep $exePath -Force
}

Remove-Item -Recurse -Force build -ErrorAction SilentlyContinue
Remove-Item -Force "$AppName.spec" -ErrorAction SilentlyContinue

# --- Summary -----------------------------------------------------------------------------
Write-Host ""
Write-Host "=== Done ===" -ForegroundColor Green
Get-ChildItem dist | Select-Object `
    @{N = 'Artifact'; E = { $_.Name } },
    @{N = 'Size'; E = { if ($_.PSIsContainer) { '<folder>' } else { "$([math]::Round($_.Length/1MB,1)) MB" } } } |
    Format-Table -AutoSize

Write-Host "Try it with:" -ForegroundColor White
Write-Host "  .\dist\$AppName.exe" -ForegroundColor Cyan
Write-Host ""
Write-Host "The app keeps its data in %APPDATA%\$AppName and %LOCALAPPDATA%\$AppName, not next to the .exe." -ForegroundColor DarkGray
Write-Host "dist\ and build\ are in .gitignore: they are never committed." -ForegroundColor DarkGray
Write-Host ""
