import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from zatopek import cli, config, connect, onboarding
from zatopek.wizard import Wizard


class Script:
    """Stands in for the person at the keyboard and for every outside program."""

    def __init__(self, answers=(), secrets=(), tools=(), results=None, login="Logged in as Test Runner."):
        self.answers, self.secrets = list(answers), list(secrets)
        self.tools, self.results = set(tools), results or {}
        self.asked, self.printed, self.ran, self.logins = [], [], [], 0
        self.login_result = login

    def ask(self, prompt):
        self.asked.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def secret(self, prompt):
        self.asked.append(prompt)
        if not self.secrets:
            raise EOFError
        return self.secrets.pop(0)

    def which(self, tool):
        return f"/usr/local/bin/{tool}" if tool in self.tools else None

    def run(self, argv, **kwargs):
        self.ran.append([Path(argv[0]).name, *argv[1:]])
        code, text = self.results.get((Path(argv[0]).name, argv[1] if len(argv) > 1 else ""), (0, ""))
        if Path(argv[0]).name == "git" and argv[1] == "init":
            (Path(kwargs["cwd"]) / ".git").mkdir()
        return SimpleNamespace(returncode=code, stdout=text, stderr="")

    def login(self):
        self.logins += 1
        if isinstance(self.login_result, Exception):
            raise self.login_result
        return self.login_result

    def wizard(self, env=None):
        return Wizard(ask=self.ask, secret=self.secret, out=self.printed.append, env=env or {},
                      which=self.which, run=self.run, login=self.login)

    @property
    def text(self):
        return "\n".join(self.printed)


@pytest.fixture
def user_home(tmp_path, monkeypatch):
    """A pretend home folder, so nothing real is read or written."""
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    (tmp_path / "userhome").mkdir()
    return tmp_path / "userhome"


def test_a_full_first_run(tmp_path, user_home):
    script = Script(answers=[str(tmp_path / "training"), "y", "y"], secrets=["my-garmin-key"], tools={"git", "claude"})
    folder = script.wizard().run_all(None)

    assert folder == (tmp_path / "training").resolve()
    assert (folder / "AGENTS.md").is_file() and (folder / ".git").is_dir() and len(onboarding.unfinished(folder)) == 8
    key_file = user_home / ".config/garmin/connect-personal-api-key"
    assert key_file.read_text() == "my-garmin-key\n"
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert "my-garmin-key" not in script.text  # the key is never echoed
    assert script.logins == 1 and "Logged in as Test Runner." in script.text
    command = [str(Path(sys.executable).parent / "zatopek"), "--home", str(folder), "serve"]
    assert ["claude", "mcp", "remove", "zatopek", "--scope", "user"] in script.ran
    assert ["claude", "mcp", "add", "zatopek", "--scope", "user", "--", *command] in script.ran
    assert "Connected Claude Code." in script.text and "say hello" in script.text
    for step in ("[1/4]", "[2/4]", "[3/4]", "[4/4]"):
        assert step in script.text


def test_nobody_at_the_keyboard_takes_safe_defaults(tmp_path, user_home, monkeypatch):
    monkeypatch.setattr("zatopek.wizard.DEFAULT_HOME", str(tmp_path / "default-training"))
    script = Script(tools={"codex"})  # every question hits end-of-input
    folder = script.wizard().run_all(None)
    assert folder == (tmp_path / "default-training").resolve() and (folder / "zatopek.toml").is_file()
    assert not (user_home / ".config/garmin").exists()  # no key was invented
    assert script.logins == 1  # the default answer to "log in now?" is yes; the login itself then asks
    assert ["codex", "mcp", "add", "zatopek", "--", str(Path(sys.executable).parent / "zatopek"),
            "--home", str(folder), "serve"] in script.ran


def test_running_it_again_keeps_everything(tmp_path, user_home):
    home = tmp_path / "training"
    Script(answers=[str(home), "n"], secrets=["first-key"]).wizard().run_all(None)
    (home / "AGENTS.md").write_text("# My own coach\n- **Goal race:** Sub-4 marathon\n")
    (home / "reference/setup.md").unlink()

    env = {"GARMINTOKENS": '{"saved": "login"}'}
    script = Script(answers=["", ""], secrets=["should-not-be-used"])  # Enter keeps the saved key
    script.wizard(env).run_all(str(home))
    assert (home / "AGENTS.md").read_text().startswith("# My own coach")  # never overwritten
    assert (home / "reference/setup.md").is_file()  # a missing starter file is put back
    assert (user_home / ".config/garmin/connect-personal-api-key").read_text() == "first-key\n"
    assert "Already logged in to Garmin." in script.text and script.logins == 0
    assert "Using the training folder that is already in" in script.text


def test_a_folder_with_other_files_is_refused(tmp_path, user_home):
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "holiday.jpg").write_text("x")
    script = Script(answers=[str(photos), str(tmp_path / "training")])
    assert script.wizard().run_all(None, skip_garmin=True, skip_connect=True) == (tmp_path / "training").resolve()
    assert "already has other files in it" in script.text and sorted(p.name for p in photos.iterdir()) == ["holiday.jpg"]
    with pytest.raises(config.ConfigError, match="not empty"):
        Script().wizard().run_all(str(photos), skip_garmin=True, skip_connect=True)


def test_garmin_problems_do_not_stop_setup(tmp_path, user_home, monkeypatch):
    fake_gc = Path(sys.executable).parent / "gc-personal"
    assert fake_gc.exists()  # installed with the package, so the key check runs
    script = Script(answers=[str(tmp_path / "t"), "y"], secrets=["bad-key"],
                    results={("gc-personal", "--quiet"): (1, "401 Unauthorized")}, login=RuntimeError("Too many requests"))
    script.wizard().run_all(None, skip_connect=True)
    assert "Garmin did not accept the key (401 Unauthorized)" in script.text
    assert "Login failed: Too many requests" in script.text and "All set." in script.text

    timeout = Script(answers=[str(tmp_path / "t2"), "y", "n"], secrets=["key"])  # yes replace the key, no login
    timeout.run = lambda argv, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(argv, 60))
    timeout.wizard().run_all(None, skip_connect=True)
    assert "Couldn't reach Garmin to check the key" in timeout.text


def test_skipping_and_declining(tmp_path, user_home):
    script = Script(answers=[str(tmp_path / "t"), "n"], tools={"claude", "agy"})
    script.wizard().run_all(None, skip_garmin=True)
    assert script.logins == 0 and not (user_home / ".config").exists()
    assert ["agy", "mcp", "add", "zatopek", "--", str(Path(sys.executable).parent / "zatopek"),
            "--home", str((tmp_path / "t").resolve()), "serve"] in script.ran  # end-of-input means yes for the second app
    assert not any(call[:3] == ["claude", "mcp", "add"] for call in script.ran)  # declined

    none = Script(answers=[str(tmp_path / "t3")])
    none.wizard().run_all(None, skip_garmin=True)
    assert "No AI app was connected automatically" in none.text and "== ChatGPT ==" in none.text


def test_an_app_that_refuses_falls_back_to_manual_steps(tmp_path):
    script = Script(results={("codex", "mcp"): (1, "error: unknown flag")})
    ok, message = connect.register("chatgpt", tmp_path, run=script.run, command="/bin/zatopek")
    assert not ok and "codex refused (error: unknown flag)" in message and "zatopek connect chatgpt" in message

    def missing(argv, **kwargs):
        raise OSError("not found")

    ok, message = connect.register("gemini", tmp_path, run=missing)
    assert not ok and "Couldn't run agy" in message
    assert connect.detect(lambda tool: None) == {}
    assert connect.detect(lambda tool: "/bin/" + tool) == {"claude": "/bin/claude", "chatgpt": "/bin/codex", "gemini": "/bin/agy"}


def test_setup_command_line(tmp_path, user_home, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError()))
    assert cli.main(["--home", str(tmp_path / "t"), "setup", "--skip-garmin", "--skip-connect"]) == 0
    out = capsys.readouterr().out
    assert (tmp_path / "t/zatopek.toml").is_file() and "All set." in out and "== Claude ==" in out
