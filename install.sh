#!/usr/bin/env bash
# Zatopek installer for macOS and Linux.
#
# It installs Zatopek into its own folder (~/.zatopek by default), then starts the guided setup:
# training folder, Garmin, and your AI app. Run it again any time to update; your training
# folder and saved keys are never overwritten.
#
#   bash install.sh [options passed on to `zatopek setup`]
#   bash install.sh --yes     ask nothing: for scripts and AI agents. Garmin is left for you to connect.
#
# Settings (environment variables):
#   ZATOPEK_PREFIX   where to install             (default: ~/.zatopek)
#   ZATOPEK_SOURCE   what to install: a folder, archive or URL
#                    (default: this folder if it is a Zatopek checkout, else the latest from GitHub)
#   ZATOPEK_NO_SETUP set to 1 to install only and skip the guided setup
#
# To remove Zatopek: delete ~/.zatopek and ~/.local/bin/zatopek, and remove "zatopek" from your
# AI app's server list. Your training folder is yours and is left alone.

set -euo pipefail

REPO_ARCHIVE="https://github.com/jakewagner/zatopek/archive/refs/heads/main.tar.gz"
MIN_MINOR=12

say() { printf '%s\n' "$*"; }
fail() { printf '\nerror: %s\n' "$*" >&2; exit 1; }

# A Python 3.12+ on this machine, if there is one.
find_python() {
  local candidate
  for candidate in python3.14 python3.13 python3.12 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, $MIN_MINOR) else 1)" 2>/dev/null; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

main() {
  local prefix="${ZATOPEK_PREFIX:-$HOME/.zatopek}"
  local venv="$prefix/venv"
  local here source python
  here="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"

  if [ -n "${ZATOPEK_SOURCE:-}" ]; then
    source="$ZATOPEK_SOURCE"
  elif [ -n "$here" ] && [ -f "$here/pyproject.toml" ] && grep -q '^name = "zatopek"' "$here/pyproject.toml"; then
    source="$here"
  else
    source="$REPO_ARCHIVE"
  fi

  say "Installing Zatopek into $prefix"
  mkdir -p "$prefix"

  if python="$(find_python)"; then
    say "  using $("$python" --version 2>&1) at $python"
    # --clear rebuilds the private environment, so an update never mixes old and new files.
    "$python" -m venv --clear "$venv" || fail "Couldn't create a Python environment in $venv.
On Debian or Ubuntu, install the venv module first: sudo apt install python3-venv"
  elif command -v uv >/dev/null 2>&1; then
    say "  no Python 3.$MIN_MINOR+ found; asking uv for one"
    uv venv --quiet --clear --seed --python "3.$MIN_MINOR" "$venv" || fail "uv couldn't create a Python 3.$MIN_MINOR environment."
  else
    fail "Zatopek needs Python 3.$MIN_MINOR or newer, and none was found.
Install it, then run this again:
  macOS:    download the installer from https://www.python.org/downloads/  (or: brew install python)
  Linux:    use your package manager, e.g. sudo apt install python3 python3-venv
Your current python3 is: $(python3 --version 2>&1 || echo 'not installed')"
  fi

  say "  downloading and installing (this takes a minute)"
  "$venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip
  "$venv/bin/python" -m pip install --quiet --disable-pip-version-check "$source" ||
    fail "The install failed. Check your internet connection and run this again."
  "$venv/bin/zatopek" --version >/dev/null || fail "Zatopek installed but won't start."

  # Make `zatopek` available as a command, where there is a usual place for it.
  local bin="$HOME/.local/bin"
  mkdir -p "$bin"
  ln -sf "$venv/bin/zatopek" "$bin/zatopek"
  say "  installed $("$venv/bin/zatopek" --version)"
  case ":$PATH:" in
    *":$bin:"*) ;;
    *) say "  note: $bin is not on your PATH, so call it by its full path: $bin/zatopek" ;;
  esac

  if [ "${ZATOPEK_NO_SETUP:-0}" = "1" ]; then
    say "Installed. Run this when you're ready:  $bin/zatopek setup"
    return 0
  fi

  local arg unattended=0
  for arg in "$@"; do
    case "$arg" in -y|--yes) unattended=1 ;; esac
  done

  say ""
  # When this script was piped in (curl ... | bash) the keyboard isn't on stdin, so ask the terminal.
  if [ "$unattended" = 1 ]; then
    exec "$venv/bin/zatopek" setup "$@" </dev/null
  elif [ -t 0 ]; then
    exec "$venv/bin/zatopek" setup "$@"
  elif (exec </dev/tty) 2>/dev/null; then
    exec "$venv/bin/zatopek" setup "$@" </dev/tty
  else
    say "No keyboard to ask questions on, so setup was skipped. Run:  $bin/zatopek setup"
  fi
}

# Everything runs from main, so a download that was cut short can't run half a script.
main "$@"
