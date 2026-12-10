"""Keeping an installed Zatopek up to date, and removing it.

Zatopek is installed from a release on GitHub into its own folder (see install.sh and install.ps1),
so updates come from GitHub's releases too. A release carries a requirements.txt that names the
exact version of everything to install and the fingerprint (sha256) each download must match.

Nothing updates by itself. At most once a day the server looks up the newest release's version
number, and if it is ahead of this one the coach is told to mention it. The athlete then runs
`zatopek update` when they choose to.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from importlib import metadata
from pathlib import Path

from . import __version__, connect, garmin, onboarding
from .wizard import KEY_PAGE

RELEASES = "https://github.com/jakewagner/zatopek/releases"
VERSION_URL = f"{RELEASES}/latest/download/version.txt"
VERSION_ENV = "ZATOPEK_VERSION"          # update to this release, not the newest
SOURCE_ENV = "ZATOPEK_SOURCE"            # a release's requirements.txt; or for development a folder or archive
NO_CHECK_ENV = "ZATOPEK_NO_UPDATE_CHECK"  # set to 1 to never look up the newest version
CHECK_EVERY = 24 * 60 * 60                # seconds between look-ups
BEARER_CACHE_FILE = "~/.config/garmin/connect-personal-api-bearer-token.json"
TOKEN_FILE = "garmin_tokens.json"


# ---------- is there a newer version? ----------
def parse(version: str) -> tuple[int, ...]:
    """'0.12.1' -> (0, 12, 1). Anything after the first part that isn't a number is ignored."""
    numbers = []
    for part in version.strip().split("."):
        if not part.isdigit():
            break
        numbers.append(int(part))
    return tuple(numbers)


def requirements_url(version: str) -> str:
    """Where a release keeps the list of everything it installs."""
    return f"{RELEASES}/download/v{version.removeprefix('v')}/requirements.txt"


def fetch_latest(timeout: float = 3.0) -> str | None:
    """The newest release's version number, or None when it can't be read."""
    try:
        request = urllib.request.Request(VERSION_URL, headers={"User-Agent": "zatopek-update-check"})
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            text = reply.read(200).decode("utf-8", "replace").strip()
    except (OSError, ValueError):
        return None
    return text if re.fullmatch(r"\d+(\.\d+)*", text) else None


def cache_file() -> Path:
    return Path(sys.prefix) / "update-check.json"  # inside Zatopek's own folder


def latest(now: float | None = None, fetch=fetch_latest, cache: Path | None = None) -> str | None:
    """The newest known version, looking it up at most once every ``CHECK_EVERY`` seconds."""
    now = time.time() if now is None else now
    cache = cache_file() if cache is None else cache
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
        checked, known = float(saved.get("checked", 0)), saved.get("latest")
    except (OSError, ValueError, AttributeError, TypeError):
        checked, known = None, None  # never looked, or the note of it can't be read
    if checked is not None and 0 <= now - checked < CHECK_EVERY:
        return known
    known = fetch() or known
    try:  # remember that we looked, even when offline, so a session never waits twice a day
        cache.write_text(json.dumps({"checked": now, "latest": known}), encoding="utf-8")
    except OSError:
        pass
    return known


def notice(env=None, **lookup) -> str | None:
    """A line for the coach when a newer version exists, else None."""
    env = os.environ if env is None else env
    if env.get(NO_CHECK_ENV):
        return None
    newest = latest(**lookup)
    if not newest or parse(newest) <= parse(__version__):
        return None
    return (f"UPDATE AVAILABLE: Zatopek {newest} is out and this is {__version__}. Mention it to the athlete "
            "once, briefly, at a natural point: they can update by running `zatopek update` in a terminal "
            "and then starting a new chat. Carry on coaching either way.")


# ---------- how this copy was installed ----------
def editable() -> bool:
    """True for a developer's copy that runs straight from a source checkout."""
    try:
        text = metadata.distribution("zatopek").read_text("direct_url.json")
        return bool(json.loads(text or "{}").get("dir_info", {}).get("editable"))
    except (metadata.PackageNotFoundError, ValueError):
        return False


def install_folder() -> Path | None:
    """The folder the install script made, when this copy runs from it and nothing else lives there."""
    venv = Path(sys.prefix)
    if venv.name != "venv" or not (venv / "pyvenv.cfg").is_file() or editable():
        return None
    folder = venv.parent
    try:
        others = {entry.name for entry in folder.iterdir()} - {"venv", "venv.old", "bin"}
    except OSError:
        return None
    return None if others else folder


# ---------- update ----------
def update(*, out=print, run=subprocess.run, env=None, fetch=fetch_latest) -> int:
    env = os.environ if env is None else env
    if editable():
        out("This copy runs from a source checkout, so update it there with `git pull`.")
        return 1
    if connect.WINDOWS and sys.argv[0].lower().endswith(".exe"):
        # zatopek.exe can't be replaced while it is the program doing the replacing.
        out("On Windows, update with the `zatopek` command the installer added, or with:")
        out(f"  {subprocess.list2cmdline([sys.executable, '-m', 'zatopek', 'update'])}")
        return 1
    source, wanted = env.get(SOURCE_ENV), ""
    pip = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    if source and not source.lower().endswith(".txt"):
        # For development: a folder or archive. Zatopek itself is always replaced, then anything
        # new it depends on is added. Nothing is pinned or fingerprinted here.
        steps = [[*pip, "--force-reinstall", "--no-deps", source], [*pip, source]]
    else:
        if not source:
            wanted = (env.get(VERSION_ENV) or "").removeprefix("v")
            if not wanted:
                wanted = fetch(timeout=10.0)
                if not wanted:
                    out("Couldn't reach GitHub to find the newest version. Check your internet connection "
                        "and try again.")
                    return 1
                if parse(wanted) <= parse(__version__):
                    out(f"Zatopek {__version__} is the newest version. Nothing to do.")
                    return 0
            source = requirements_url(wanted)
        # One step: pip downloads every file and checks it against its fingerprint before it
        # changes anything, so a failed download or a file that doesn't match leaves this copy as it was.
        steps = [[*pip, "--require-hashes", "--only-binary", ":all:", "-r", source]]
    out(f"Updating Zatopek from {source}")
    try:
        for step in steps:
            done = run(step)
            if done.returncode != 0:
                out("The update didn't go through. If a download failed, nothing was changed: check your "
                    "internet connection and try again.")
                if connect.WINDOWS:
                    out("If a file was in use, close your AI apps and run `zatopek update` again.")
                out("If Zatopek no longer starts, run the install script again: it puts a working copy back.")
                return 1
    except OSError as e:
        out(f"Couldn't start the update: {e}")
        return 1
    try:
        cache_file().unlink()  # so the "update available" note goes away
    except OSError:
        pass
    shown = run([sys.executable, "-c", "import zatopek; print(zatopek.__version__)"], capture_output=True, text=True)
    after = (shown.stdout or "").strip() or "the newest version"
    if wanted and parse(after) != parse(wanted):
        out(f"The update ran, but Zatopek is still {after} and not {wanted}. Run the install script again: "
            "it builds a fresh copy and keeps this one until the new one works.")
        return 1
    out(f"Zatopek {after} is installed" + (f" (was {__version__})." if after != __version__ else "."))
    out("Start a new chat in your AI app to use it. Your training folder was not touched.")
    return 0


# ---------- uninstall ----------
def _command_link(folder: Path) -> Path | None:
    """The `zatopek` link install.sh made, when it still points into ``folder``."""
    link = Path.home() / ".local" / "bin" / "zatopek"
    try:
        if link.is_symlink() and folder.resolve() in link.resolve().parents:
            return link
    except OSError:
        pass
    return None


def _leave_user_path(folder: Path) -> bool:
    """Take the installer's ``bin`` folder out of the Windows user PATH."""
    import winreg  # only exists on Windows

    wanted = os.path.normcase(str(folder / "bin")).rstrip("\\")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            value, kind = winreg.QueryValueEx(key, "Path")
            entries = [entry for entry in value.split(";") if entry]
            kept = [entry for entry in entries if os.path.normcase(entry).rstrip("\\") != wanted]
            if len(kept) == len(entries):
                return False
            winreg.SetValueEx(key, "Path", 0, kind, ";".join(kept))
            return True
    except OSError:
        return False


def _remove_folder(folder: Path) -> None:
    if os.name == "nt":
        # Windows won't delete a program while it is running, and this is that program. Hand the
        # job to a small command that waits a few seconds for us to finish first.
        subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & rmdir /s /q "{folder}"', cwd=str(Path.home()),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        shutil.rmtree(folder)


def garmin_files(env=None) -> list[Path]:
    """Where the Garmin key and login are saved on this computer."""
    env = os.environ if env is None else env
    files = [Path(onboarding.PERSONAL_KEY_FILE).expanduser(), Path(BEARER_CACHE_FILE).expanduser()]
    store = env.get(garmin.TOKENS_ENV) or garmin.DEFAULT_TOKENS
    if not store.lstrip().startswith("{"):
        files.append(Path(store).expanduser() / TOKEN_FILE)
    return files


def uninstall(*, out=print, ask=input, yes=False, forget_garmin=False, which=shutil.which, run=subprocess.run,
              folder: Path | None | bool = True, remove_folder=_remove_folder, env=None) -> int:
    """Remove Zatopek from this computer. The training folder is never touched."""
    folder = install_folder() if folder is True else folder
    apps = connect.detect(which)
    saved = [path for path in garmin_files(env) if path.is_file()]

    out("This removes Zatopek from this computer:")
    if folder:
        out(f"  - the program, in {folder}")
    for client in apps:
        out(f"  - its entry in {connect.APPS[client][1]}")
    if forget_garmin:
        for path in saved:
            out(f"  - {path}")
    out("Your training folder is yours and stays where it is.")
    if not yes:
        try:
            answer = ask("Go ahead? (y/N): ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            out("Nothing was removed.")
            return 1

    for client, tool_path in apps.items():
        gone = connect.unregister(client, run=run, tool_path=tool_path)
        out(f"Removed from {connect.APPS[client][1]}." if gone else f"{connect.APPS[client][1]} had no Zatopek entry.")
    out('If you added Zatopek to another app by hand, take "zatopek" out of that app\'s server list.')

    if forget_garmin:
        for path in saved:
            try:
                path.unlink()
                out(f"Deleted {path}")
            except OSError as e:
                out(f"Couldn't delete {path}: {e.strerror or e}")
        out(f"The key still works until it expires. To cancel it now, delete it on Garmin's page: {KEY_PAGE}")
    elif saved:
        out("Your saved Garmin key and login were left in place. Add --forget-garmin to delete them:")
        for path in saved:
            out(f"  {path}")

    if not folder:
        out("This copy wasn't put here by the install script, so the program itself was left alone.")
        out("Remove it the way it was installed, for example: pip uninstall zatopek")
        return 0
    if os.name == "nt":
        if _leave_user_path(folder):
            out("Took Zatopek out of your PATH.")
    else:
        link = _command_link(folder)
        if link:
            link.unlink()
    try:
        remove_folder(folder)
    except OSError as e:
        out(f"Couldn't delete {folder}: {e.strerror or e}. Delete that folder yourself to finish.")
        return 1
    if os.name == "nt":
        out("Zatopek is removed. Its folder disappears in a few seconds; if an AI app still has Zatopek")
        out(f"running, close the app and delete {folder} yourself.")
    else:
        out("Zatopek is removed.")
    return 0
