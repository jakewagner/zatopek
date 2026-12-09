import subprocess
from pathlib import Path

import pytest

from zatopek import tools
from zatopek.tools import ToolCall, Toolbox

PLAN = "plans/EXAMPLE_week.md"


def box(cfg, confirm=lambda q: True, **kwargs):
    return Toolbox(cfg, confirm, **kwargs)


def call(name, **arguments):
    return ToolCall("id1", name, arguments)


# ---------- tools ----------
def test_list_and_read_files(cfg, home):
    text, error = box(cfg).run(call("list_files", path="."))
    assert not error
    assert "plans/" in text.splitlines() and "AGENTS.md" in text.splitlines()
    assert ".gitignore" not in text  # hidden files stay out of sight
    text, error = box(cfg).run(call("read_file", path="reference/weekly-review.md"))
    assert not error and text.startswith("# Weekly review")


@pytest.mark.parametrize("path, message", [
    ("../outside.md", "outside the training repo"),
    ("/etc/passwd", "outside the training repo"),
    ("plans/../../x.md", "outside the training repo"),
    (".gitignore", "hidden file"),
    (".git/config", "hidden file"),
    ("missing.md", "doesn't exist"),
    ("plans", "is a folder"),
])
def test_read_refuses_paths_it_should_not_touch(cfg, path, message):
    text, error = box(cfg).run(call("read_file", path=path))
    assert error and message in text


def test_symlink_out_of_the_repo_is_refused(cfg, home, tmp_path_factory):
    secret = tmp_path_factory.mktemp("elsewhere") / "secret.md"
    secret.write_text("token")
    (home / "link.md").symlink_to(secret)
    text, error = box(cfg).run(call("read_file", path="link.md"))
    assert error and "outside the training repo" in text


def test_write_and_edit_markdown(cfg, home):
    text, error = box(cfg).run(call("write_file", path="log/2027-03.md", content="# Log\nWeek 1: fine\n"))
    assert (text, error) == ("Created log/2027-03.md.", False)
    text, error = box(cfg).run(call("edit_file", path="log/2027-03.md", old="fine", new="strong"))
    assert not error and (home / "log/2027-03.md").read_text() == "# Log\nWeek 1: strong\n"
    text, error = box(cfg).run(call("edit_file", path="log/2027-03.md", old="nope", new="x"))
    assert error and "appears 0 times" in text
    (home / "log/2027-03.md").write_text("a a")
    text, error = box(cfg).run(call("edit_file", path="log/2027-03.md", old="a", new="b"))
    assert error and "appears 2 times" in text


@pytest.mark.parametrize("path, message", [
    ("scripts/run.py", "only writes markdown"),
    ("garmin/pushed.json", "managed by zatopek"),
    (".env", "hidden file"),
    ("../evil.md", "outside the training repo"),
    ("plans", "only writes markdown"),
])
def test_write_refuses_anything_but_markdown_and_the_config(cfg, home, path, message):
    text, error = box(cfg).run(call("write_file", path=path, content="x"))
    assert error and message in text


def test_a_broken_config_is_rejected_and_the_old_one_restored(cfg, home):
    before = (home / "zatopek.toml").read_text()
    text, error = box(cfg).run(call("write_file", path="zatopek.toml", content="[targets.hr]\nE = [150, 100]\n"))
    assert error and "invalid, so it was not saved" in text and "must be [low, high]" in text
    assert (home / "zatopek.toml").read_text() == before

    text, error = box(cfg).run(call("edit_file", path="zatopek.toml", old="E = [100, 150]", new="E = [100, 146]"))
    assert not error
    # the next check picks up the new target straight away
    text, error = box(cfg).run(call("check_plan", path=PLAN))
    assert "heart.rate.zone 100-146 bpm" in text


def test_check_plan_and_its_errors(cfg, home):
    text, error = box(cfg).run(call("check_plan", path=PLAN))
    assert not error and "2027-03-04  Threshold 2x2km" in text and "pace.zone 5:10-5:25/km" in text
    (home / "plans/bad.md").write_text("```garmin\n2027-03-02 | Easy | 8Q\n```\n")
    text, error = box(cfg).run(call("check_plan", path="plans/bad.md"))
    assert error and "bad.md:2: Can't parse step '8Q'" in text
    text, error = box(cfg).run(call("check_plan", path="AGENTS.md"))
    assert error and "no ```garmin block" in text


def test_push_plan_asks_first_and_sends_nothing_when_declined(cfg, home, fake):
    asked = []
    declined = box(cfg, confirm=lambda q: asked.append(q) or False, connect=lambda: fake)
    text, error = declined.run(call("push_plan", path=PLAN))
    assert not error and "declined, so nothing was sent" in text
    assert "Send these 6 sessions" in asked[0] and "2027-03-06  Long run" in asked[0]
    assert fake.calls == [] and not (home / "garmin").exists()

    text, error = box(cfg, connect=lambda: fake).run(call("push_plan", path=PLAN))
    assert not error and text.count("pushed ") == 6
    assert len(fake.of("schedule")) == 6


def test_push_plan_with_a_bad_plan_never_asks_or_connects(cfg, home):
    (home / "plans/bad.md").write_text("```garmin\n2027-03-02 | Gym | @gym\n```\n")
    toolbox = box(cfg, confirm=lambda q: pytest.fail("must not ask"), connect=lambda: pytest.fail("must not connect"))
    text, error = toolbox.run(call("push_plan", path="plans/bad.md"))
    assert error and "unknown marker @gym" in text


def test_garmin_data_runs_only_allowed_commands(cfg, home):
    ran = []

    def runner(argv, cwd, timeout=90):
        ran.append(argv)
        return 0, '[{"activityName": "Easy"}]'

    toolbox = box(cfg, run=runner)
    text, error = toolbox.run(call("garmin_data", command="activities", args=["--start-date", "2027-03-01", "--limit", "5"]))
    assert not error and "Easy" in text
    assert ran[0][1:] == ["--quiet", "activities", "--start-date", "2027-03-01", "--limit", "5"]
    assert Path(ran[0][0]).stem == "gc-personal" and Path(ran[0][0]).is_absolute()  # gc-personal.exe on Windows

    for command, args, message in [
        ("refresh-token", [], "Unknown command"),
        ("activity-download", ["1"], "Unknown command"),
        ("activities", ["--api-key", "x"], "isn't allowed"),
        ("activities", ["--api-key-file=/etc/passwd"], "isn't allowed"),
        ("activities", ["--output", "x"], "isn't allowed"),
        ("activities", ["; rm -rf ~"], "isn't allowed"),
        ("activities", ["$(whoami)"], "isn't allowed"),
        ("activities", ["../../etc/passwd"], "isn't allowed"),
    ]:
        text, error = toolbox.run(call("garmin_data", command=command, args=args))
        assert error and message in text, (command, args)
    assert len(ran) == 1

    failing = box(cfg, run=lambda argv, cwd, timeout=90: (1, "401 key expired"))
    text, error = failing.run(call("garmin_data", command="sleep", args=[]))
    assert error and "401 key expired" in text


def test_garmin_scheduled(cfg):
    class Client:
        def get_scheduled_workouts(self, year, month):
            return {"calendarItems": [{"id": 1, "itemType": "workout", "date": "2999-01-01", "title": "Far future"}]}

    text, error = box(cfg, connect=lambda: Client()).run(call("garmin_scheduled", months=1))
    assert (text, error) == ("2999-01-01  Far future", False)
    text, error = box(cfg).run(call("garmin_scheduled", months=40))
    assert error and "between 1 and 12" in text


def test_save_changes_commits_to_git(cfg, home):
    text, error = box(cfg).run(call("save_changes", message="first"))
    assert not error and "not a git repository" in text

    def git(*args):
        return subprocess.run(["git", *args], cwd=home, capture_output=True, text=True, check=True).stdout

    git("init", "-q")
    git("config", "user.email", "coach@example.com")
    git("config", "user.name", "Coach")
    text, error = box(cfg).run(call("save_changes", message="Set up   the repo\nwith a profile"))
    assert (text, error) == ("Committed: Set up the repo with a profile", False)
    assert git("log", "--oneline").count("\n") == 1 and git("status", "--short") == ""
    text, error = box(cfg).run(call("save_changes", message="again"))
    assert "Nothing has changed" in text


def test_save_changes_works_for_someone_who_never_set_git_up(cfg, home, tmp_path, monkeypatch):
    (tmp_path / "empty-gitconfig").write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "empty-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(name, raising=False)
    subprocess.run(["git", "init", "-q"], cwd=home, check=True)
    text, error = box(cfg).run(call("save_changes", message="first week"))
    assert (text, error) == ("Committed: first week", False)
    author = subprocess.run(["git", "log", "-1", "--format=%an <%ae>"], cwd=home, capture_output=True, text=True).stdout
    assert author.strip() == "Zatopek coach <coach@zatopek.invalid>"


def test_bad_calls_come_back_as_errors_the_model_can_read(cfg):
    for bad, message in [
        (ToolCall("1", "launch_rocket", {}), "no tool named"),
        (ToolCall("1", "read_file", None, "Expecting value"), "not valid JSON"),
        (call("read_file"), "missing path"),
        (call("read_file", path="a.md", mode="rw"), "unknown mode"),
        (call("read_file", path=5), "path must be a string"),
        (call("garmin_scheduled", months=True), "months must be a integer"),
    ]:
        text, error = box(cfg).run(bad)
        assert error and message in text, bad


def test_long_output_is_cut_with_a_notice(cfg, home):
    (home / "log/huge.md").write_text("x" * (tools.MAX_RESULT + 500))
    text, error = box(cfg).run(call("read_file", path="log/huge.md"))
    assert not error and "500 more characters were not shown" in text and len(text) < tools.MAX_RESULT + 200


def test_every_tool_spec_has_a_handler_and_a_closed_schema():
    for spec in tools.SPECS:
        assert hasattr(Toolbox, f"_{spec.name}"), spec.name
        assert spec.parameters["additionalProperties"] is False
        assert set(spec.parameters["required"]) == set(spec.parameters["properties"])

