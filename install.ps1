# Zatopek installer for Windows.
#
# It installs Zatopek into its own folder, then starts the guided setup: training folder, Garmin,
# and your AI app. Run it again any time to update; your training folder and saved keys are
# never overwritten.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1 [options passed on to `zatopek setup`]
#   powershell -ExecutionPolicy Bypass -File install.ps1 --yes
#       ask nothing: for scripts and AI agents. Garmin is left for you to connect.
#
# Settings (environment variables):
#   ZATOPEK_PREFIX   where to install             (default: %LOCALAPPDATA%\zatopek)
#   ZATOPEK_SOURCE   what to install: a folder, archive or URL
#                    (default: this folder if it is a Zatopek checkout, else the latest from GitHub)
#   ZATOPEK_NO_SETUP set to 1 to install only and skip the guided setup
#
# Later: `zatopek update` gets the newest version, and `zatopek uninstall` removes everything
# this script added. Your training folder is left alone.
#
# Works in Windows PowerShell 5.1 (the one that comes with Windows) and in PowerShell 7.

$ErrorActionPreference = 'Stop'

$RepoArchive = 'https://github.com/jakewagner/zatopek/archive/refs/heads/main.tar.gz'
$MinMinor = 12

function Fail([string]$Message) {
    Write-Host ''
    Write-Host "error: $Message" -ForegroundColor Red
    exit 1
}

# Runs a program and reports whether it worked, without letting its error output stop the script.
function Test-Runs([string]$Program, [string[]]$Arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Program @Arguments *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $previous
    }
}

# A Python 3.12+ on this machine, as the command (and arguments) that starts it, or $null.
function Find-Python {
    $check = "import sys; raise SystemExit(0 if sys.version_info >= (3, $MinMinor) else 1)"
    $candidates = @(
        @('py', '-3'),      # the launcher that python.org's installer adds
        @('python'),
        @('python3')
    )
    foreach ($candidate in $candidates) {
        $program = $candidate[0]
        if (-not (Get-Command $program -ErrorAction SilentlyContinue)) { continue }
        $extra = @()
        if ($candidate.Count -gt 1) { $extra = $candidate[1..($candidate.Count - 1)] }
        if (Test-Runs $program ($extra + @('-c', $check))) { return ,$candidate }
    }
    return $null
}

function Install-Zatopek([string[]]$SetupArguments) {
    $prefix = $env:ZATOPEK_PREFIX
    if (-not $prefix) { $prefix = Join-Path $env:LOCALAPPDATA 'zatopek' }
    $venv = Join-Path $prefix 'venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    $zatopek = Join-Path $venv 'Scripts\zatopek.exe'
    $bin = Join-Path $prefix 'bin'

    $source = $env:ZATOPEK_SOURCE
    if (-not $source) {
        $source = $RepoArchive
        if ($PSScriptRoot) {
            $project = Join-Path $PSScriptRoot 'pyproject.toml'
            if ((Test-Path $project) -and (Select-String -Path $project -Pattern '^name = "zatopek"' -Quiet)) {
                $source = $PSScriptRoot
            }
        }
    }

    Write-Host "Installing Zatopek into $prefix"
    New-Item -ItemType Directory -Force -Path $prefix | Out-Null

    $found = Find-Python
    if ($found) {
        $program = $found[0]
        $extra = @()
        if ($found.Count -gt 1) { $extra = $found[1..($found.Count - 1)] }
        $version = & $program @extra --version 2>&1
        Write-Host "  using $version"
        # --clear rebuilds the private environment, so an update never mixes old and new files.
        & $program @extra -m venv --clear $venv
        if ($LASTEXITCODE -ne 0) {
            Fail "Couldn't create a Python environment in $venv.`nIf an AI app is using Zatopek right now, close it and run this again, or run: zatopek update"
        }
    } elseif (Get-Command uv -ErrorAction SilentlyContinue) {
        Write-Host "  no Python 3.$MinMinor+ found; asking uv for one"
        & uv venv --quiet --clear --seed --python "3.$MinMinor" $venv
        if ($LASTEXITCODE -ne 0) { Fail "uv couldn't create a Python 3.$MinMinor environment." }
    } else {
        Fail @"
Zatopek needs Python 3.$MinMinor or newer, and none was found.
Install it, then run this again:
  1. Download the Windows installer from https://www.python.org/downloads/
  2. Run it and tick "Add python.exe to PATH" on the first screen
  3. Close this window, open a new PowerShell window, and run this script again
"@
    }

    Write-Host '  downloading and installing (this takes a minute)'
    & $python -m pip install --quiet --disable-pip-version-check --upgrade pip
    & $python -m pip install --quiet --disable-pip-version-check $source
    if ($LASTEXITCODE -ne 0) { Fail 'The install failed. Check your internet connection and run this again.' }
    if (-not (Test-Runs $zatopek @('--version'))) { Fail "Zatopek installed but won't start." }

    # Make `zatopek` available as a command. Only this small folder goes on PATH, so the private
    # Python environment never gets in the way of another Python on this computer.
    New-Item -ItemType Directory -Force -Path $bin | Out-Null
    # The command starts Python directly, not zatopek.exe: that file locks itself while it runs,
    # which would stop `zatopek update` from replacing it.
    $shim = "@echo off`r`n`"$python`" -m zatopek %*`r`n"
    [System.IO.File]::WriteAllText((Join-Path $bin 'zatopek.cmd'), $shim, [System.Text.Encoding]::ASCII)
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $entries = @()
    if ($userPath) { $entries = $userPath.Split(';') | Where-Object { $_ } }
    if ($entries -notcontains $bin) {
        [Environment]::SetEnvironmentVariable('Path', (($entries + $bin) -join ';'), 'User')
        Write-Host "  added $bin to your PATH (new PowerShell windows will find the zatopek command)"
    }
    $env:Path = "$bin;$env:Path"
    Write-Host "  installed $(& $zatopek --version)"

    $interactive = [Environment]::UserInteractive -and -not [Console]::IsInputRedirected
    $unattended = ($SetupArguments -contains '--yes') -or ($SetupArguments -contains '-y')
    if ($unattended) {
        Write-Host ''
        & $zatopek setup @SetupArguments
        exit $LASTEXITCODE
    } elseif ($env:ZATOPEK_NO_SETUP -eq '1') {
        Write-Host "Installed. Run this when you're ready:  zatopek setup"
    } elseif (-not $interactive) {
        Write-Host 'No keyboard to ask questions on, so setup was skipped. Run:  zatopek setup'
    } else {
        Write-Host ''
        & $zatopek setup @SetupArguments
        exit $LASTEXITCODE
    }
}

# Everything runs from one function, so a download that was cut short can't run half a script.
Install-Zatopek $args
