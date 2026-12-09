"""`zatopek setup`: one guided run that takes a new user from installed to ready.

It makes the training folder, saves the Garmin key, logs in to Garmin for pushing workouts, and
connects whichever AI apps it finds on this computer. Every step can be skipped and the whole
thing can be run again later; it never overwrites a training folder or a saved key without asking.
"""
from __future__ import annotations

import getpass
import os
import shutil
import subprocess
from pathlib import Path

from . import config, connect, garmin, onboarding

DEFAULT_HOME = "~/zatopek-training"
KEY_PAGE = "https://connect.garmin.com/app/settings/personalApiToken"


class Wizard:
    def __init__(self, *, ask=input, secret=getpass.getpass, out=print, env=None, which=shutil.which,
                 run=subprocess.run, login=garmin.login, unattended=False):
        self.ask_fn, self.secret_fn, self.out = ask, secret, out
        # unattended: nothing is asked and every default is taken (`zatopek setup --yes`).
        # nobody: a question was asked and there was no keyboard to answer it.
        self.unattended, self.nobody = unattended, False
        self.env = os.environ if env is None else env
        self.which, self.run, self.login = which, run, login

    # ----- asking -----
    def ask(self, question: str, default: str = "") -> str:
        if self.unattended:
            return default
        hint = f" [{default}]" if default else ""
        try:
            answer = self.ask_fn(f"{question}{hint}: ").strip()
        except EOFError:  # nobody is at the keyboard: take the default
            answer, self.nobody = "", True
        return answer or default

    def yes(self, question: str, default: bool = True) -> bool:
        answer = self.ask(f"{question} ({'Y/n' if default else 'y/N'})").lower()
        return default if not answer else answer in ("y", "yes")

    def heading(self, number: int, title: str) -> None:
        self.out(f"\n[{number}/4] {title}")

    # ----- steps -----
    def training_folder(self, given: str | None) -> Path:
        self.heading(1, "Your training folder")
        self.out("Your plans, logs and coach instructions live here as plain text files.")
        chosen = given or self.env.get(config.HOME_ENV)
        while True:
            home = Path(chosen or self.ask("Where should it live?", DEFAULT_HOME)).expanduser().resolve()
            if (home / config.CONFIG_NAME).is_file():
                self.out(f"Using the training folder that is already in {home}.")
                onboarding.create(home, out=lambda line: None)  # adds any starter file a newer version brought
                return home
            if onboarding.is_empty(home):
                made, _ = onboarding.create(home, out=lambda line: None)
                self.out(f"Created {home} ({made} files).")
                self._git_init(home)
                return home
            self.out(f"{home} already has other files in it. Pick an empty folder or a new name.")
            if chosen or self.unattended or self.nobody:  # asking again won't change the answer
                raise config.ConfigError(f"{home} is not empty and is not a training folder. "
                                         "Choose another with: zatopek --home <folder> setup")
            chosen = None

    def _git_init(self, home: Path) -> None:
        if (home / ".git").exists() or not self.which("git"):
            return
        done = self.run(["git", "init", "-q"], cwd=home, capture_output=True, text=True)
        if done.returncode == 0:
            self.out("Started a git history there, so every change your coach makes can be undone.")

    def garmin_key(self, skip: bool) -> None:
        self.heading(2, "Reading your Garmin data")
        if self.unattended:
            self.out("Left for you: this needs a key that only you should type.")
            return
        if skip:
            self.out("Skipped.")
            return
        key_file = Path(onboarding.PERSONAL_KEY_FILE).expanduser()
        if onboarding.garmin_status(self.env)["reading"]:
            if not self.yes("A Garmin key is already saved. Replace it?", default=False):
                return
        self.out("This uses Garmin's official Personal API: a key that only reads your own data.")
        self.out(f"Create one at {KEY_PAGE}")
        self.out("then paste it here. It is saved on this computer only, outside your training folder.")
        self.out("Garmin makes you pick an expiry for the key, from 30 days to 1 year. When it runs out your")
        self.out("coach can no longer see your runs: make a new key and run `zatopek setup` again.")
        try:
            key = self.secret_fn("Garmin Personal API key (hidden, Enter to skip): ").strip()
        except EOFError:
            key = ""
        if not key:
            self.out("Skipped. Your coach can still plan, but it won't see your runs. Run `zatopek setup` again to add it.")
            return
        key_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        key_file.write_text(key + "\n", encoding="utf-8")
        key_file.chmod(0o600)  # no effect on Windows, where the home folder is already private
        self.out(f"Saved to {key_file}.")
        self._check_key()

    def _check_key(self) -> None:
        program = connect.installed("gc-personal")
        if not program:
            return
        try:
            done = self.run([program, "--quiet", "profile-settings"], capture_output=True, text=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError):
            self.out("Couldn't reach Garmin to check the key. It will be tried again when your coach first needs it.")
            return
        if done.returncode == 0:
            self.out("Garmin accepted the key.")
        else:
            reason = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or ["no reason given"]
            self.out(f"Garmin did not accept the key ({reason[0][:120]}). Check it and run `zatopek setup` again.")

    def garmin_login(self, skip: bool) -> None:
        self.heading(3, "Sending workouts to your watch")
        if self.unattended:
            self.out("Left for you: this needs your Garmin login, which only you should type.")
            return
        if skip:
            self.out("Skipped.")
            return
        if onboarding.garmin_status(self.env)["pushing"]:
            self.out("Already logged in to Garmin.")
            return
        self.out("Garmin's official API can't add workouts, so this part uses the community `garminconnect`")
        self.out("library with your Garmin login. Garmin doesn't support it and it can stop working. Your")
        self.out("password is used once to log in and is not stored.")
        if not self.yes("Log in to Garmin now?"):
            self.out("Skipped. Your coach can still write plans; run `zatopek login` when you want them on your watch.")
            return
        try:
            self.out(self.login())
        except (KeyboardInterrupt, EOFError):
            self.out("\nLogin cancelled. Run `zatopek login` to try again.")
        except Exception as e:  # wrong password, blocked network, Garmin changed something
            self.out(f"Login failed: {str(e)[:200]}\nTurn off any VPN and run `zatopek login` to try again.")

    def ai_apps(self, home: Path, skip: bool) -> None:
        self.heading(4, "Connecting your AI app")
        found = {} if skip else connect.detect(self.which)
        connected = []
        for client in found:
            label = connect.APPS[client][1]
            if not self.yes(f"Found {label} on this computer. Connect it?"):
                continue
            ok, message = connect.register(client, home, run=self.run, tool_path=found[client])
            self.out(message)
            if ok:
                connected.append(client)
        if connected:
            self.out("\nFor Claude Desktop or another app, run `zatopek connect` to see the steps.")
            return
        self.out("" if skip else "No AI app was connected automatically. Here is how to connect one yourself:\n")
        self.out(connect.guide(home))

    def run_all(self, home: str | None, *, skip_garmin: bool = False, skip_connect: bool = False) -> Path:
        self.out("Setting up Zatopek. Each step can be skipped, and you can run this again any time.")
        folder = self.training_folder(home)
        self.garmin_key(skip_garmin)
        self.garmin_login(skip_garmin)
        self.ai_apps(folder, skip_connect)
        self.out(f"\nAll set. Your training folder is {folder}.")
        if self.unattended:
            self.out("To connect Garmin, run `zatopek setup` yourself in a terminal. It asks for your Garmin key\n"
                     "and login there; never paste them into a chat.")
        self.out("Open a new chat in your AI app and say hello: your coach will take it from there.")
        return folder
