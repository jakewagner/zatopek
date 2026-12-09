import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import zatopek
from test_server import call
from zatopek import cli, maintain, server

DAY = maintain.CHECK_EVERY


class Fetch:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def __call__(self):
        self.calls += 1
        return self.answers.pop(0) if self.answers else None


# ---------- is there a newer version? ----------
def test_versions_compare_as_numbers():
    assert maintain.parse("0.10.0") > maintain.parse("0.9.3") > maintain.parse("0.9")
    assert maintain.parse("1.2.0rc1") == (1, 2) and maintain.parse("junk") == ()


def test_notice_only_when_github_is_ahead(tmp_path, monkeypatch):
    monkeypatch.setattr(maintain, "__version__", "0.3.0")
    newer = maintain.notice(env={}, now=1000.0, fetch=Fetch("0.4.0"), cache=tmp_path / "a.json")
    assert "Zatopek 0.4.0 is out and this is 0.3.0" in newer and "`zatopek update`" in newer
    assert maintain.notice(env={}, now=1000.0, fetch=Fetch("0.3.0"), cache=tmp_path / "b.json") is None
    assert maintain.notice(env={}, now=1000.0, fetch=Fetch("0.2.9"), cache=tmp_path / "c.json") is None


def test_it_looks_once_a_day_and_never_when_switched_off(tmp_path, monkeypatch):
    monkeypatch.setattr(maintain, "__version__", "0.3.0")
    cache, fetch = tmp_path / "check.json", Fetch("0.4.0", "0.5.0")
    assert "0.4.0" in maintain.notice(env={}, now=1000.0, fetch=fetch, cache=cache)
    assert "0.4.0" in maintain.notice(env={}, now=1000.0 + DAY - 1, fetch=fetch, cache=cache) and fetch.calls == 1
    assert "0.5.0" in maintain.notice(env={}, now=1000.0 + DAY + 1, fetch=fetch, cache=cache) and fetch.calls == 2

    off = Fetch("9.9.9")
    assert maintain.notice(env={maintain.NO_CHECK_ENV: "1"}, fetch=off, cache=tmp_path / "off.json") is None
    assert off.calls == 0 and not (tmp_path / "off.json").exists()


def test_being_offline_is_quiet_and_is_not_retried_all_day(tmp_path):
    cache, fetch = tmp_path / "check.json", Fetch(None, None)
    assert maintain.notice(env={}, now=1000.0, fetch=fetch, cache=cache) is None
    assert maintain.notice(env={}, now=2000.0, fetch=fetch, cache=cache) is None and fetch.calls == 1
    cache.write_text("not json")  # a damaged file just means looking again
    assert maintain.notice(env={}, now=3000.0, fetch=fetch, cache=cache) is None and fetch.calls == 2
    assert maintain.latest(now=4000.0, fetch=fetch, cache=tmp_path / "no-such-folder" / "x.json") is None


def test_the_coach_is_told_at_the_start_of_a_session(home):
    quiet = server.build(home, env={})
    assert "UPDATE AVAILABLE" not in call(quiet, "start_session")[0]
    told = server.build(home, env={}, update_notice=lambda: "UPDATE AVAILABLE: Zatopek 9.0.0 is out.")
    text, error = call(told, "start_session")
    assert not error and text.rstrip().endswith("UPDATE AVAILABLE: Zatopek 9.0.0 is out.")

    def broken():
        raise RuntimeError("no network")

    text, error = call(server.build(home, env={}, update_notice=broken), "start_session")
    assert not error and "Now:" in text  # a failed look-up never spoils a session


def test_the_version_number_lives_in_one_place():
    pyproject = (Path(__file__).parent.parent / "pyproject.toml").read_text()
    assert 'dynamic = ["version"]' in pyproject and "\nversion =" not in pyproject
    assert maintain.parse(zatopek.__version__)


# ---------- update ----------
def test_update_reinstalls_from_github_then_reports(monkeypatch, tmp_path):
    monkeypatch.setattr(maintain, "editable", lambda: False)
    monkeypatch.setattr(sys, "argv", ["zatopek", "update"])
    monkeypatch.setattr(maintain, "__version__", "0.3.0")
    cache = tmp_path / "check.json"
    cache.write_text(json.dumps({"checked": 1.0, "latest": "0.4.0"}))
    monkeypatch.setattr(maintain, "cache_file", lambda: cache)
    ran, said = [], []

    def run(argv, **kwargs):
        ran.append(argv)
        return SimpleNamespace(returncode=0, stdout="0.4.0\n")

    assert maintain.update(out=said.append, run=run, env={}) == 0
    pip = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    assert ran[0] == [*pip, "--force-reinstall", "--no-deps", maintain.SOURCE] and ran[1] == [*pip, maintain.SOURCE]
    assert "Zatopek 0.4.0 is installed (was 0.3.0)." in said and not cache.exists()
    assert "training folder was not touched" in said[-1]

    ran.clear()
    assert maintain.update(out=said.append, run=run, env={maintain.SOURCE_ENV: "/somewhere/else"}) == 0
    assert ran[0][-1] == "/somewhere/else"


def test_starting_through_python_works_and_windows_uses_it(home, monkeypatch):
    import subprocess

    shown = subprocess.run([sys.executable, "-m", "zatopek", "--version"], capture_output=True, text=True)
    assert shown.returncode == 0 and shown.stdout.strip() == f"zatopek {zatopek.__version__}"
    from zatopek import connect

    monkeypatch.setattr(connect, "WINDOWS", True)
    assert connect.server_command(home)[:3] == [sys.executable, "-m", "zatopek"]  # never zatopek.exe, which locks itself
    monkeypatch.setattr(maintain, "editable", lambda: False)
    monkeypatch.setattr(sys, "argv", [r"C:\zatopek\venv\Scripts\zatopek.exe", "update"])
    said = []
    assert maintain.update(out=said.append, run=None, env={}) == 1 and "-m zatopek update" in said[-1]


def test_a_failed_update_says_so(monkeypatch):
    monkeypatch.setattr(maintain, "editable", lambda: False)
    monkeypatch.setattr(sys, "argv", ["zatopek", "update"])
    said = []
    assert maintain.update(out=said.append, run=lambda argv, **kw: SimpleNamespace(returncode=1, stdout=""), env={}) == 1
    assert "The update failed" in said[-1]


def test_a_developer_copy_is_not_updated_or_deleted(capsys):
    assert maintain.editable() and maintain.install_folder() is None  # the tests run from a checkout
    assert cli.main(["update"]) == 1 and "git pull" in capsys.readouterr().out
    said = []
    assert maintain.uninstall(out=said.append, yes=True, which=lambda tool: None, env={}) == 0
    assert "pip uninstall zatopek" in said[-1]


# ---------- uninstall ----------
@pytest.fixture
def installed(tmp_path, user_home):
    """A pretend install: the program folder, the Garmin files and a training folder."""
    folder = tmp_path / "program"
    (folder / "venv" / "bin").mkdir(parents=True)
    (folder / "venv" / "bin" / "zatopek").write_text("#!python")
    (user_home / ".config" / "garmin").mkdir(parents=True)
    (user_home / ".config" / "garmin" / "connect-personal-api-key").write_text("k")
    (user_home / ".garminconnect").mkdir()
    (user_home / ".garminconnect" / "garmin_tokens.json").write_text("{}")
    (user_home / ".garminconnect" / "something-else.json").write_text("{}")
    training = user_home / "zatopek-training"
    training.mkdir()
    (training / "AGENTS.md").write_text("# mine")
    return SimpleNamespace(folder=folder, home=user_home, training=training)


def uninstall(installed, **kwargs):
    said, ran, removed = [], [], []

    def run(argv, **kw):
        ran.append([Path(argv[0]).stem, *argv[1:]])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def remove_folder(folder):
        removed.append(folder)

    options = dict(out=said.append, run=run, folder=installed.folder, remove_folder=remove_folder, env={},
                   which=lambda tool: f"/usr/local/bin/{tool}" if tool in ("claude", "agy") else None)
    code = maintain.uninstall(**{**options, **kwargs})
    return SimpleNamespace(code=code, text="\n".join(said), ran=ran, removed=removed)


def test_uninstall_removes_the_program_and_keeps_what_is_yours(installed):
    result = uninstall(installed, yes=True)
    assert result.code == 0 and result.removed == [installed.folder]
    assert result.ran == [["claude", "mcp", "remove", "zatopek", "--scope", "user"], ["agy", "mcp", "remove", "zatopek"]]
    assert "Removed from Claude Code." in result.text and "Zatopek is removed" in result.text
    assert (installed.training / "AGENTS.md").read_text() == "# mine"
    assert (installed.home / ".config/garmin/connect-personal-api-key").exists()  # kept unless asked
    assert "--forget-garmin" in result.text


def test_uninstall_asks_first(installed):
    declined = uninstall(installed, ask=lambda prompt: "n")
    assert declined.code == 1 and declined.removed == [] and declined.ran == [] and "Nothing was removed." in declined.text

    def nobody(prompt):
        raise EOFError

    assert uninstall(installed, ask=nobody).removed == []
    assert uninstall(installed, ask=lambda prompt: "y").removed == [installed.folder]


def test_forget_garmin_deletes_only_zatopeks_own_files(installed):
    result = uninstall(installed, yes=True, forget_garmin=True)
    assert not (installed.home / ".config/garmin/connect-personal-api-key").exists()
    assert not (installed.home / ".garminconnect/garmin_tokens.json").exists()
    assert (installed.home / ".garminconnect/something-else.json").exists()  # not ours
    assert "delete it on Garmin's page" in result.text


@pytest.mark.skipif(os.name != "posix", reason="the command link is how install.sh does it")
def test_uninstall_really_deletes_the_folder_and_its_command_link(installed):
    link = installed.home / ".local" / "bin" / "zatopek"
    link.parent.mkdir(parents=True)
    link.symlink_to(installed.folder / "venv" / "bin" / "zatopek")
    other = installed.home / ".local" / "bin" / "other-tool"
    other.write_text("x")
    said = []
    assert maintain.uninstall(out=said.append, yes=True, folder=installed.folder, which=lambda tool: None, env={}) == 0
    assert not installed.folder.exists() and not link.is_symlink() and other.exists()
    assert installed.training.is_dir()


@pytest.mark.skipif(os.name != "posix", reason="the command link is how install.sh does it")
def test_a_link_to_some_other_zatopek_is_left_alone(installed, tmp_path):
    elsewhere = tmp_path / "another-install" / "zatopek"
    elsewhere.parent.mkdir()
    elsewhere.write_text("x")
    link = installed.home / ".local" / "bin" / "zatopek"
    link.parent.mkdir(parents=True)
    link.symlink_to(elsewhere)
    maintain.uninstall(out=lambda line: None, yes=True, folder=installed.folder, which=lambda tool: None, env={})
    assert link.is_symlink() and elsewhere.exists()


def test_only_a_folder_the_installer_made_counts_as_the_install(tmp_path, monkeypatch):
    monkeypatch.setattr(maintain, "editable", lambda: False)
    venv = tmp_path / "program" / "venv"
    venv.mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("")
    monkeypatch.setattr(sys, "prefix", str(venv))
    assert maintain.install_folder() == tmp_path / "program"
    (tmp_path / "program" / "bin").mkdir()
    assert maintain.install_folder() == tmp_path / "program"
    (tmp_path / "program" / "my-notes.txt").write_text("x")  # something of the user's lives there too
    assert maintain.install_folder() is None
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "program"))  # not a folder called venv
    assert maintain.install_folder() is None
