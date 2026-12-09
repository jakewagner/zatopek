import json
import os
import shlex
import tomllib

from mcp import StdioServerParameters

from test_server import use
from zatopek import cli, connect


def test_guide_covers_each_app_with_real_paths(home):
    text = connect.guide(home, command="/opt/zatopek/bin/zatopek")
    line = connect.command_line(["/opt/zatopek/bin/zatopek", "--home", str(home.resolve()), "serve"])
    assert f"claude mcp add zatopek --scope user -- {line}" in text
    assert f"codex mcp add zatopek -- {line}" in text
    assert f"agy mcp add zatopek -- {line}" in text
    for heading in ("== Claude ==", "== ChatGPT ==", "== Gemini ==", "== Any other app"):
        assert heading in text
    assert text.count("/remote-control") == 2 and "Control this Mac or PC" in text  # a phone route for each
    assert "approval prompt switched on for push_plan" in text


def test_the_printed_config_snippets_are_valid(home):
    text = connect.guide(home, command="/opt/zatopek/bin/zatopek")
    expected = ["/opt/zatopek/bin/zatopek", "--home", str(home.resolve()), "serve"]

    blocks = [json.loads(block) for block in _json_blocks(text)]
    assert len(blocks) == 3  # Claude Desktop, Gemini, any other app
    for block in blocks:
        entry = block["mcpServers"]["zatopek"]
        assert [entry["command"], *entry["args"]] == expected

    toml = "\n".join(line.strip() for line in text.splitlines() if line.startswith("    [mcp_servers") or
                     line.startswith("    command =") or line.startswith("    args ="))
    entry = tomllib.loads(toml)["mcp_servers"]["zatopek"]
    assert [entry["command"], *entry["args"]] == expected


def _json_blocks(text):
    lines, block, depth = text.splitlines(), [], 0
    for line in lines:
        stripped = line.strip()
        if depth == 0 and stripped != "{":
            continue
        block.append(stripped)
        depth += stripped.count("{") - stripped.count("}")
        if depth == 0:
            yield "\n".join(block)
            block = []


def test_paths_with_spaces_are_quoted(tmp_path):
    home = tmp_path / "my training"
    home.mkdir()
    text = connect.guide(home, "other", command="/Applications/My Tools/zatopek")
    line = next(l.strip() for l in text.splitlines() if l.strip().endswith(" serve"))
    argv = ["/Applications/My Tools/zatopek", "--home", str(home.resolve()), "serve"]
    assert line == connect.command_line(argv) and line.count('"') + line.count("'") >= 4  # both paths are quoted
    if os.name == "posix":
        assert shlex.split(line) == argv
    assert "== Claude ==" not in text and "== Any other app" in text


def test_connect_command(home, capsys):
    assert cli.main(["--home", str(home), "connect", "chatgpt"]) == 0
    out = capsys.readouterr().out
    assert "== ChatGPT ==" in out and "== Gemini ==" not in out
    start = connect.server_command(home)[0]
    assert start in out and os.path.isabs(start)  # the full path, not a bare name
    assert cli.main(["--home", str(home), "connect"]) == 0
    assert capsys.readouterr().out.count("== ") == 4


def test_the_exact_command_it_prints_starts_a_working_server(home):
    """Run the printed command the way an app would: no ZATOPEK_HOME, some other working folder."""
    text = connect.guide(home, "other")
    argv = connect.server_command(home)
    assert connect.command_line(argv) in text
    env = {k: v for k, v in os.environ.items() if k != "ZATOPEK_HOME"}
    params = StdioServerParameters(command=argv[0], args=argv[1:], env=env, cwd="/")

    async def steps(client):
        return (await client.call_tool("start_session", {})).content[0].text

    assert "SETUP IS NOT FINISHED" in use(params, steps)
