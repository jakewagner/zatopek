import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from zatopek import cli
from zatopek.coach import agent, tools
from zatopek.coach.agent import Coach
from zatopek.coach.models import ModelError, Reply, ToolCall
from zatopek.coach.tools import Toolbox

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


# ---------- the conversation loop ----------
class ScriptedModel:
    provider, name = "fake", "scripted"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def complete(self, system, history, specs):
        self.seen.append({"system": system, "history": json.loads(json.dumps(history)), "tools": [s.name for s in specs]})
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def tool_reply(*calls, text=""):
    return Reply(text=text, tool_calls=list(calls), stop="tools", provider="fake", raw=[{"kept": True}])


def coach_with(cfg, model, **kwargs):
    return Coach(cfg, model, lambda q: True, now=lambda: datetime(2027, 3, 2, 7, 5), **kwargs)


def test_a_turn_runs_tools_then_answers(cfg):
    model = ScriptedModel(
        tool_reply(ToolCall("a", "read_file", {"path": PLAN}), ToolCall("b", "read_file", {"path": "missing.md"})),
        Reply(text="Easy 8 km with strides today.", provider="fake"))
    used = []
    coach = coach_with(cfg, model, on_tool=used.append)

    assert coach.send("what's on today?") == "Easy 8 km with strides today."
    assert used == ["read_file", "read_file"]
    roles = [entry["role"] for entry in coach.history]
    assert roles == ["user", "assistant", "tool", "tool", "assistant"]
    assert coach.history[0]["content"] == "[Tue 2027-03-02 07:05] what's on today?"
    assert coach.history[1]["raw"] == [{"kept": True}]
    assert coach.history[2]["id"] == "a" and "Example week" in coach.history[2]["content"]
    assert coach.history[3] == {"role": "tool", "id": "b", "name": "read_file",
                                "content": "missing.md doesn't exist.", "is_error": True}
    # the second model call saw both results
    assert [e["role"] for e in model.seen[1]["history"]] == ["user", "assistant", "tool", "tool"]
    assert model.seen[0]["tools"] == [s.name for s in tools.SPECS]


def test_system_prompt_is_the_repo_instructions_and_stays_fixed(cfg, home):
    model = ScriptedModel(Reply(text="one"), Reply(text="two"), Reply(text="three"))
    coach = coach_with(cfg, model)
    coach.send("hi")
    (home / "AGENTS.md").write_text("# Changed mid-conversation\n")
    coach.send("again")
    assert model.seen[0]["system"] == model.seen[1]["system"]
    assert model.seen[0]["system"].startswith(agent.PREAMBLE)
    assert "## Coaching rules" in model.seen[0]["system"] and "@AGENTS.md" not in model.seen[0]["system"]
    assert "2027" not in agent.PREAMBLE  # nothing in the fixed part changes from day to day
    coach.reset()
    coach.send("fresh")
    assert coach.history[0]["content"].endswith("fresh") and "Changed mid-conversation" in model.seen[2]["system"]


def test_instructions_fall_back_to_claude_md_or_a_hint(cfg, home):
    (home / "AGENTS.md").unlink()
    (home / "CLAUDE.md").write_text("# Old style instructions\n")
    assert agent.load_instructions(cfg) == "# Old style instructions"
    (home / "CLAUDE.md").write_text("@AGENTS.md\n")
    assert "zatopek init" in agent.load_instructions(cfg)


def test_refusals_cut_offs_and_runaway_loops_leave_a_usable_history(cfg, monkeypatch):
    model = ScriptedModel(Reply(stop="refusal"), Reply(text="Half a pl", stop="length"), Reply(text="fine"))
    coach = coach_with(cfg, model)
    assert "declined" in coach.send("one")
    reply = coach.send("two")
    assert reply.startswith("Half a pl") and "cut off" in reply
    assert coach.send("three") == "fine"
    assert [e["role"] for e in coach.history] == ["user", "assistant"] * 3

    monkeypatch.setattr(agent, "MAX_STEPS", 3)
    looping = ScriptedModel(*[tool_reply(ToolCall(str(i), "list_files", {"path": "."})) for i in range(3)])
    coach = coach_with(cfg, looping)
    assert "stopped after 3 steps" in coach.send("go")
    assert coach.history[-1]["role"] == "assistant" and coach.history[-2]["role"] == "tool"


def test_a_model_failure_is_raised_and_the_next_message_still_works(cfg):
    model = ScriptedModel(tool_reply(ToolCall("a", "list_files", {"path": "."})), ModelError("Couldn't reach it"),
                          Reply(text="back"))
    coach = coach_with(cfg, model)
    with pytest.raises(ModelError, match="Couldn't reach it"):
        coach.send("hi")
    assert coach.history[-1]["role"] == "assistant"
    assert coach.send("still there?") == "back"


def test_long_conversations_are_trimmed_rarely_and_provider_copies_dropped(cfg, monkeypatch):
    monkeypatch.setattr(agent, "KEEP_TURNS", 4)
    replies = []
    for i in range(6):
        replies += [tool_reply(ToolCall(f"t{i}", "list_files", {"path": "."})), Reply(text=f"reply {i}", raw=[{"n": i}])]
    model = ScriptedModel(*replies)
    coach = coach_with(cfg, model)
    for i in range(5):
        coach.send(f"message {i}")
    assert sum(e["role"] == "user" for e in coach.history) == 5  # over the limit, trimmed on the next send
    assert all(e["raw"] for e in coach.history if e["role"] == "assistant")

    coach.send("message 5")
    users = [e["content"] for e in coach.history if e["role"] == "user"]
    assert [u.split("] ")[1] for u in users] == ["message 3", "message 4", "message 5"]
    assert coach.history[0]["role"] == "user"  # never starts mid-turn
    sent = model.seen[-2]["history"]  # what the model saw right after the trim
    kept = [e for e in sent if e["role"] == "assistant"]
    assert kept and all(e["raw"] is None for e in kept)  # old reasoning is not replayed after a cut
    assert all(e["tool_calls"] or e["text"] for e in kept)  # but text and tool calls are
    assert coach.history[-1]["raw"] == [{"n": 5}]  # new turns keep theirs again


# ---------- command line ----------
def test_chat_one_shot_message(home, capsys, monkeypatch):
    model = ScriptedModel(tool_reply(ToolCall("a", "check_plan", {"path": PLAN})), Reply(text="Plan looks right."))
    monkeypatch.setattr(cli, "build_model", lambda cfg: model)
    assert cli.main(["--home", str(home), "chat", "-m", "check my plan"]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "Plan looks right." and "[check_plan]" in captured.err


def test_chat_never_pushes_without_someone_to_confirm(home, capsys, monkeypatch, fake):
    model = ScriptedModel(tool_reply(ToolCall("a", "push_plan", {"path": PLAN})), Reply(text="Not sent."))
    monkeypatch.setattr(cli, "build_model", lambda cfg: model)
    monkeypatch.setattr("zatopek.garmin.connect", lambda: pytest.fail("must not reach Garmin"))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.main(["--home", str(home), "chat", "-m", "push it"]) == 0
    assert "nobody is here to confirm" in capsys.readouterr().err
    assert "declined" in model.seen[1]["history"][-1]["content"]


def test_chat_session_commands_and_confirmation(home, capsys, monkeypatch, fake):
    model = ScriptedModel(tool_reply(ToolCall("a", "push_plan", {"path": PLAN})), Reply(text="Pushed six sessions."),
                          ModelError("Couldn't reach Claude."), Reply(text="Fresh start."))
    monkeypatch.setattr(cli, "build_model", lambda cfg: model)
    monkeypatch.setattr("zatopek.garmin.connect", lambda: fake)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    typed = iter(["", "push this week", "y", "hello?", "/new", "hi", "/quit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    assert cli.main(["--home", str(home), "chat"]) == 0
    captured = capsys.readouterr()
    assert "Coach ready (fake: scripted)" in captured.out
    assert "coach> Pushed six sessions." in captured.out and len(fake.of("schedule")) == 6
    assert "error: Couldn't reach Claude." in captured.err
    assert "Started a fresh conversation." in captured.out and "coach> Fresh start." in captured.out
    assert len(model.seen[-1]["history"]) == 1  # /new really cleared the history


def test_chat_reports_a_missing_model_setting(home, capsys, monkeypatch):
    monkeypatch.setenv("ZATOPEK_PROVIDER", "openai")
    monkeypatch.delenv("ZATOPEK_MODEL", raising=False)
    assert cli.main(["--home", str(home), "chat", "-m", "hi"]) == 2
    assert "Set ZATOPEK_MODEL" in capsys.readouterr().err
