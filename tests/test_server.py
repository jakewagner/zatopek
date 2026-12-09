import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from zatopek import cli, config, onboarding, server

PLAN = "plans/EXAMPLE_week.md"
NO_GARMIN = {}
WITH_GARMIN = {"GARMIN_PERSONAL_API_KEY": "k", "GARMINTOKENS": '{"oauth": "token json"}'}


def use(target, steps):
    """Connect a client to a server (in-process) or a launch command, and run ``steps`` with it."""
    async def main():
        async with Client(target) as client:
            return await steps(client)
    return asyncio.run(main())


def call(target, name, **arguments):
    async def steps(client):
        result = await client.call_tool(name, arguments)
        return result.content[0].text, bool(result.is_error)
    return use(target, steps)


def finish_setup(home):
    path = home / "AGENTS.md"
    path.write_text(path.read_text().replace("TODO", "done"))


@pytest.fixture
def srv(home, fake):
    return server.build(home, connect=lambda: fake, env=WITH_GARMIN, now=lambda: datetime(2027, 3, 2, 7, 5))


# ---------- what the client sees ----------
def test_tools_prompts_and_instructions(srv):
    async def steps(client):
        return client.instructions, (await client.list_tools()).tools, (await client.list_prompts()).prompts

    instructions, tools, prompts = use(srv, steps)
    assert "Call start_session before anything else" in instructions
    by_name = {tool.name: tool for tool in tools}
    assert list(by_name) == ["start_session", "list_files", "read_file", "write_file", "edit_file", "check_plan",
                             "push_plan", "garmin_scheduled", "garmin_data", "save_changes"]
    read_only = {name for name, tool in by_name.items() if tool.annotations.read_only_hint}
    assert read_only == {"start_session", "list_files", "read_file", "check_plan", "garmin_scheduled", "garmin_data"}
    assert by_name["push_plan"].annotations.destructive_hint and by_name["push_plan"].annotations.open_world_hint
    assert by_name["push_plan"].input_schema["required"] == ["path"]
    assert by_name["push_plan"].input_schema["properties"]["confirmed"]["default"] is False
    assert all(tool.description and tool.output_schema is None for tool in tools)
    assert "official read-only API" in by_name["garmin_data"].description
    assert [p.name for p in prompts] == ["setup", "review_week"]


# ---------- first-time setup ----------
def test_a_new_athlete_gets_the_setup_steps_first(srv, home):
    text, error = call(srv, "start_session")
    assert not error
    assert text.startswith("Now: Tuesday 2027-03-02 07:05 (")
    assert "SETUP IS NOT FINISHED" in text and "whatever their first message says" in text
    assert "Still to fill in: Goal race, Recent results, Current volume, Background, Heart rate, " \
           "Injury history, Strength and mobility, Schedule constraints." in text
    assert "# First-time setup" in text and "## 2. Interview" in text  # the setup guide itself
    assert "## Coaching rules" in text  # and the coach's standing instructions
    assert text.index("SETUP IS NOT FINISHED") < text.index("# Training repo instructions")


def test_every_other_tool_reminds_about_setup_until_it_is_done(srv, home):
    text, _ = call(srv, "list_files")
    assert text.startswith("AGENTS.md\n") and text.endswith(server.SETUP_NOTE)
    assert call(srv, "check_plan", path=PLAN)[0].endswith(server.SETUP_NOTE)

    # the coach fills in the profile through the same tools, one field at a time
    profile = (home / "AGENTS.md").read_text()
    for line in [l for l in profile.splitlines() if "TODO" in l]:
        text, error = call(srv, "edit_file", path="AGENTS.md", old=line, new=line.split("TODO")[0] + "known")
        assert not error
    assert not text.endswith(server.SETUP_NOTE)  # the last edit finished it
    assert onboarding.unfinished(home) == []
    assert "[Note from Zatopek" not in call(srv, "list_files")[0]

    text, _ = call(srv, "start_session")
    assert "Setup is done." in text and "SETUP IS NOT FINISHED" not in text and "# First-time setup" not in text
    assert "**Goal race:** known" in text


def test_setup_detection(home):
    assert len(onboarding.unfinished(home)) == 8
    (home / "AGENTS.md").write_text("# Coach\n- **Goal race:** Sub-4 marathon, 2027-10-17\n- **Heart rate:** TODO\n"
                                    "Notes: nothing TODO with the profile here.\n")
    assert onboarding.unfinished(home) == ["Heart rate"]
    (home / "AGENTS.md").unlink()
    assert "AGENTS.md is missing" in onboarding.unfinished(home)[0]  # CLAUDE.md only points at it
    (home / "CLAUDE.md").write_text("# Old style\n- **Goal race:** 10k in May\n")
    assert onboarding.unfinished(home) == []


def test_setup_guide_falls_back_to_the_packaged_copy(home):
    (home / "reference/setup.md").unlink()  # a repo made before the guide existed
    assert onboarding.setup_guide(home).startswith("# First-time setup")
    (home / "reference/setup.md").write_text("# My own setup\n")
    assert onboarding.setup_guide(home) == "# My own setup"


def test_session_start_reports_missing_garmin_credentials(home, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))  # no key file or saved login here
    text, _ = call(server.build(home, env=NO_GARMIN), "start_session")
    assert "reading data: NOT connected" in text and "pushing workouts: NOT connected" in text
    assert "reference/garmin-setup.md" in text
    assert onboarding.garmin_status(NO_GARMIN) == {"reading": False, "pushing": False}

    (tmp_path / ".garminconnect").mkdir()
    (tmp_path / ".garminconnect/garmin_tokens.json").write_text("{}")
    (tmp_path / ".config/garmin").mkdir(parents=True)
    (tmp_path / ".config/garmin/connect-personal-api-key").write_text("k")
    assert onboarding.garmin_status(NO_GARMIN) == {"reading": True, "pushing": True}
    assert onboarding.garmin_status({"GARMINTOKENS": str(tmp_path / "nowhere")})["pushing"] is False
    assert onboarding.garmin_status(WITH_GARMIN) == {"reading": True, "pushing": True}


def test_session_start_uses_the_athletes_timezone(home):
    path = home / "zatopek.toml"
    path.write_text(path.read_text().replace(f'timezone = "{config.load(home).timezone}"', 'timezone = "America/Toronto"'))
    utc = datetime.fromisoformat("2027-03-02T03:30:00+00:00")
    text, _ = call(server.build(home, env=WITH_GARMIN, now=lambda: utc), "start_session")
    assert text.startswith("Now: Monday 2027-03-01 22:30 (America/Toronto).")


# ---------- the tools ----------
def test_files_and_plans_through_the_server(srv, home):
    finish_setup(home)
    assert call(srv, "write_file", path="log/2027-03.md", content="# March\n") == ("Created log/2027-03.md.", False)
    assert call(srv, "read_file", path="log/2027-03.md") == ("# March\n", False)
    assert call(srv, "edit_file", path="log/2027-03.md", old="March", new="March 2027")[0] == "Edited log/2027-03.md."
    text, error = call(srv, "check_plan", path=PLAN)
    assert not error and "2027-03-04  Threshold 2x2km" in text


@pytest.mark.parametrize("name, arguments, message", [
    ("read_file", {"path": "../outside.md"}, "outside the training repo"),
    ("read_file", {"path": ".git/config"}, "hidden file"),
    ("write_file", {"path": "run.py", "content": "x"}, "only writes markdown"),
    ("write_file", {"path": "zatopek.toml", "content": "[targets.hr]\nE = [150, 100]\n"}, "invalid, so it was not saved"),
    ("garmin_data", {"command": "refresh-token"}, "Unknown command"),
    ("garmin_data", {"command": "activities", "args": ["--api-key", "x"]}, "isn't allowed"),
    ("garmin_scheduled", {"months": 40}, "less than or equal to 12"),
    ("read_file", {}, "path"),
    ("launch_rocket", {}, "launch_rocket"),
])
def test_refusals_come_back_as_errors_the_model_can_read(srv, name, arguments, message):
    text, error = call(srv, name, **arguments)
    assert error and message in text


def test_push_is_a_preview_until_confirmed(home, fake):
    finish_setup(home)
    srv = server.build(home, connect=lambda: pytest.fail("a preview must not touch Garmin"), env=WITH_GARMIN)
    text, error = call(srv, "push_plan", path=PLAN)
    assert not error and "2027-03-06  Long run" in text and "Nothing has been sent." in text
    assert not (home / "garmin").exists()

    srv = server.build(home, connect=lambda: fake, env=WITH_GARMIN)
    text, error = call(srv, "push_plan", path=PLAN, confirmed=True)
    assert not error and text.count("pushed ") == 6 and len(fake.of("schedule")) == 6

    (home / "plans/bad.md").write_text("```garmin\n2027-03-02 | Easy | 8Q\n```\n")
    text, error = call(srv, "push_plan", path="plans/bad.md", confirmed=True)
    assert error and "Can't parse step '8Q'" in text and len(fake.of("schedule")) == 6


def test_garmin_reads_through_the_server(home):
    finish_setup(home)
    ran = []

    class Calendar:
        def get_scheduled_workouts(self, year, month):
            return {"calendarItems": [{"id": 1, "itemType": "workout", "date": "2999-01-01", "title": "Far future"}]}

    srv = server.build(home, connect=lambda: Calendar(), env=WITH_GARMIN,
                       run=lambda argv, cwd, timeout=90: (ran.append(argv), (0, '[{"activityName": "Easy"}]'))[1])
    assert call(srv, "garmin_scheduled") == ("2999-01-01  Far future", False)
    text, error = call(srv, "garmin_data", command="activities", args=["--limit", "5"])
    assert not error and "Easy" in text and ran[0][1:] == ["--quiet", "activities", "--limit", "5"]
    assert call(srv, "garmin_data", command="sleep")[1] is False and ran[1][1:] == ["--quiet", "sleep"]


# ---------- running it ----------
def test_serve_only_listens_on_this_machine(home, monkeypatch):
    assert server.is_loopback("127.0.0.1") and server.is_loopback("localhost") and server.is_loopback("::1")
    assert not server.is_loopback("0.0.0.0") and not server.is_loopback("192.168.1.20") and not server.is_loopback("example.com")
    with pytest.raises(config.ConfigError, match="no sign-in yet"):
        server.serve(home, http=True, host="0.0.0.0")
    assert cli.main(["--home", str(home), "serve", "--http", "--host", "0.0.0.0"]) == 2

    started = []
    monkeypatch.setattr(server.MCPServer, "run", lambda self, transport, **kw: started.append((transport, kw)))
    assert cli.main(["--home", str(home), "serve"]) == 0
    assert cli.main(["--home", str(home), "serve", "--http", "--port", "8123"]) == 0
    assert started == [("stdio", {}), ("streamable-http", {"host": "127.0.0.1", "port": 8123})]


def test_serve_fills_an_empty_data_folder_but_never_a_used_one(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(server.MCPServer, "run", lambda self, transport, **kw: None)
    fresh = tmp_path / "data"
    monkeypatch.setenv("ZATOPEK_HOME", str(fresh))
    assert cli.main(["serve"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""  # stdout belongs to the protocol
    assert "Created a new training repo" in captured.err
    assert (fresh / "AGENTS.md").is_file() and (fresh / "reference/setup.md").is_file() and len(onboarding.unfinished(fresh)) == 8

    (fresh / "AGENTS.md").write_text("# Mine now\n")
    assert cli.main(["serve"]) == 0 and (fresh / "AGENTS.md").read_text() == "# Mine now\n"

    used = tmp_path / "photos"
    used.mkdir()
    (used / "holiday.jpg").write_text("x")
    assert cli.main(["--home", str(used), "serve"]) == 2
    assert sorted(p.name for p in used.iterdir()) == ["holiday.jpg"]
    assert "No zatopek.toml" in capsys.readouterr().err


def test_the_real_command_over_stdio(home):
    """Launch `zatopek serve` as a separate process and talk to it the way an AI app would."""
    program = Path(sys.executable).parent / "zatopek"
    env = {**os.environ, "ZATOPEK_HOME": str(home)}
    params = StdioServerParameters(command=str(program), args=["serve"], env=env)

    async def steps(client):
        tools = [tool.name for tool in (await client.list_tools()).tools]
        briefing = (await client.call_tool("start_session", {})).content[0].text
        plan = await client.call_tool("check_plan", {"path": PLAN})
        refused = await client.call_tool("read_file", {"path": "/etc/passwd"})
        return tools, briefing, plan, refused

    tools, briefing, plan, refused = use(params, steps)
    assert len(tools) == 10 and "SETUP IS NOT FINISHED" in briefing
    assert not plan.is_error and "Long run" in plan.content[0].text
    assert refused.is_error and "outside the training repo" in refused.content[0].text
