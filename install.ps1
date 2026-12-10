# Zatopek installer for Windows.
#
# It installs the newest release of Zatopek into its own folder, then starts the guided setup:
# training folder, Garmin, and your AI app.
#
# Every release names the exact version of everything it installs, and each download has to match
# a known fingerprint (sha256) or the install stops. Run this again any time to repair or update:
# the copy you have stays in place until the new one works, and your training folder and saved
# keys are never overwritten.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1 [options passed on to `zatopek setup`]
#   powershell -ExecutionPolicy Bypass -File install.ps1 --yes
#       ask nothing: for scripts and AI agents. Garmin is left for you to connect.
#
# Settings (environment variables):
#   ZATOPEK_PREFIX   where to install             (default: %LOCALAPPDATA%\zatopek)
#   ZATOPEK_VERSION  which release to install, e.g. 0.2.0   (default: the newest)
#   ZATOPEK_SOURCE   install something else: a release's requirements.txt, or for development a
#                    folder or archive (default: this folder if it is a Zatopek checkout)
#   ZATOPEK_NO_SETUP set to 1 to install only and skip the guided setup
#
# Later: `zatopek update` gets the newest version, and `zatopek uninstall` removes everything
# this script added. Your training folder is left alone.
#
# Works in Windows PowerShell 5.1 (the one that comes with Windows) and in PowerShell 7.

$ErrorActionPreference = 'Stop'

$Releases = 'https://github.com/jakewagner/zatopek/releases'
$MinMinor = 12

# Set while a new copy is being built: where it goes, and where the copy from before is waiting.
$script:Venv = $null
$script:Old = $null
$script:Failed = $false

function Fail([string]$Message) {
    throw [System.InvalidOperationException]::new($Message)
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

# Installs what $Source names with the Python at $Python; check $LASTEXITCODE afterwards.
# A release's requirements.txt, and a checkout's requirements.lock, pin every package and give
# the fingerprint each download must match.
function Install-From([string]$Python, [string]$Source) {
    $pip = @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check')
    $pinned = @('--require-hashes', '--only-binary', ':all:')
    $lock = $null
    if ($Source -notmatch '^[A-Za-z][A-Za-z0-9+.-]+://') { $lock = Join-Path $Source 'requirements.lock' }
    if ($Source -like '*.txt') {
        & $Python @pip @pinned -r $Source | Out-Host
    } elseif ($lock -and (Test-Path -LiteralPath $lock)) {
        & $Python @pip @pinned -r $lock | Out-Host
        if ($LASTEXITCODE -eq 0) { & $Python @pip --no-deps $Source | Out-Host }
    } else {
        & $Python @pip $Source | Out-Host
    }
}

# Runs whenever this script stops early: the copy that was installed before goes back in place.
function Restore-Old {
    if (-not $script:Old -or -not (Test-Path -LiteralPath $script:Old)) { return }
    try {
        if (Test-Path -LiteralPath $script:Venv) { Remove-Item -LiteralPath $script:Venv -Recurse -Force }
        Rename-Item -LiteralPath $script:Old -NewName 'venv'
        Write-Host 'The version you had before is back in place, so nothing has changed.'
    } catch {
        Write-Host "Couldn't put the earlier version back: $($_.Exception.Message)"
        Write-Host 'Run this script again to finish the install.'
    }
}

function Install-Zatopek([string[]]$SetupArguments) {
    $prefix = $env:ZATOPEK_PREFIX
    if (-not $prefix) { $prefix = Join-Path $env:LOCALAPPDATA 'zatopek' }
    $venv = Join-Path $prefix 'venv'
    $old = Join-Path $prefix 'venv.old'
    $python = Join-Path $venv 'Scripts\python.exe'
    $zatopek = Join-Path $venv 'Scripts\zatopek.exe'
    $bin = Join-Path $prefix 'bin'

    $source = $env:ZATOPEK_SOURCE
    if (-not $source) {
        if ($env:ZATOPEK_VERSION) {
            $source = "$Releases/download/v$($env:ZATOPEK_VERSION.TrimStart('v'))/requirements.txt"
        } else {
            $source = "$Releases/latest/download/requirements.txt"
        }
        if ($PSScriptRoot) {
            $project = Join-Path $PSScriptRoot 'pyproject.toml'
            if ((Test-Path $project) -and (Select-String -Path $project -Pattern '^name = "zatopek"' -Quiet)) {
                $source = $PSScriptRoot
            }
        }
    }

    Write-Host "Installing Zatopek into $prefix"
    New-Item -ItemType Directory -Force -Path $prefix | Out-Null

    # Keep the copy that is installed now until the new one works. It waits in venv.old, and
    # Restore-Old returns it if anything below fails or this script is stopped.
    if (Test-Path -LiteralPath $old) {  # left by a run that was cut off: use whichever copy still starts
        if (Test-Runs $python @('-m', 'zatopek', '--version')) {
            Remove-Item -LiteralPath $old -Recurse -Force
        } else {
            if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force }
            Rename-Item -LiteralPath $old -NewName 'venv'
        }
    }
    $script:Venv = $venv
    if (Test-Path -LiteralPath $venv) {
        try {
            Rename-Item -LiteralPath $venv -NewName 'venv.old'
        } catch {
            Fail "Zatopek is in use, so it can't be replaced. Close your AI apps (Claude, ChatGPT, Antigravity) and run this again. Nothing was changed."
        }
        $script:Old = $old
    }

    $found = Find-Python
    if ($found) {
        $program = $found[0]
        $extra = @()
        if ($found.Count -gt 1) { $extra = $found[1..($found.Count - 1)] }
        $version = & $program @extra --version 2>&1
        Write-Host "  using $version"
        # --clear starts the private environment from empty, so old and new files never mix.
        & $program @extra -m venv --clear $venv
        if ($LASTEXITCODE -ne 0) { Fail "Couldn't create a Python environment in $venv." }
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
    Install-From $python $source
    if ($LASTEXITCODE -ne 0) { Fail 'The install failed: the reason is just above. If a download failed, check your internet connection and run this again.' }
    if (-not (Test-Runs $zatopek @('--version'))) { Fail "Zatopek installed but won't start." }

    # The new copy works, so the old one can go. If Windows won't delete it right now, the next
    # run of this script clears it.
    if ($script:Old) {
        $script:Old = $null
        try { Remove-Item -LiteralPath $old -Recurse -Force } catch { }
    }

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
try {
    Install-Zatopek $args
} catch {
    Write-Host ''
    Write-Host "error: $($_.Exception.Message)" -ForegroundColor Red
    $script:Failed = $true
} finally {
    Restore-Old
}
if ($script:Failed) { exit 1 }
