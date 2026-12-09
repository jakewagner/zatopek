"""Instructions for connecting an AI app to this computer's Zatopek server.

Every app here does the same thing: it starts ``zatopek serve`` on this computer when it needs
the coach's tools. Nothing is hosted, so there is no sign-in and nothing to deploy. The steps
differ only in where each app keeps its list of servers, so this prints them with the real
paths filled in.

Only the Claude Code steps have been run by the authors. The others follow each app's own
documentation as of December 2026 and may drift as those apps change.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

CLIENTS = ("claude", "chatgpt", "gemini", "other")
NAME = "zatopek"
WINDOWS = os.name == "nt"
# app -> (its command-line tool, what to call it). These tools can register a server themselves.
APPS = {
    "claude": ("claude", "Claude Code"),
    "chatgpt": ("codex", "Codex (shared with the ChatGPT desktop app)"),
    "gemini": ("agy", "Antigravity"),
}


def installed(name: str) -> str | None:
    """The full path of a program installed alongside Zatopek (``name.exe`` on Windows), if any."""
    # Where this Python keeps its commands, then beside Python itself, then anywhere on PATH.
    for folder in (Path(sysconfig.get_path("scripts")), Path(sys.executable).parent):
        for candidate in (folder / name, folder / f"{name}.exe"):
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name)


def program() -> str:
    """The full path of the ``zatopek`` command, so apps that don't share the shell's PATH find it."""
    return installed(NAME) or NAME


def command_line(argv: list[str]) -> str:
    """``argv`` as one line the athlete can paste into their own shell."""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def server_command(home: Path, command: str | None = None) -> list[str]:
    """The command an AI app runs to start the server."""
    if command is None and WINDOWS:
        # On Windows zatopek.exe locks its own file for as long as it runs, and an AI app keeps
        # the server running for hours. Started through Python instead, `zatopek update` can
        # replace the program while the app is open.
        start = [sys.executable, "-m", NAME]
    else:
        start = [command or program()]
    return [*start, "--home", str(Path(home).resolve()), "serve"]


def detect(which=shutil.which) -> dict[str, str]:
    """The AI apps on this computer that Zatopek can connect by itself."""
    return {client: path for client, (tool, _) in APPS.items() if (path := which(tool))}


def add_command(client: str, argv: list[str]) -> list[str]:
    tool = APPS[client][0]
    scope = ["--scope", "user"] if client == "claude" else []  # every project, not just this folder
    return [tool, "mcp", "add", NAME, *scope, "--", *argv]


def register(client: str, home: Path, run=subprocess.run, command: str | None = None,
             tool_path: str | None = None) -> tuple[bool, str]:
    """Add (or update) Zatopek in an AI app's list of servers, using that app's own command.

    ``tool_path`` is where that command lives. Windows needs it: there these tools are often
    ``.cmd`` files, which can't be started by their bare name.
    """
    tool, label = APPS[client]
    argv = server_command(home, command)
    scope = ["--scope", "user"] if client == "claude" else []
    start = tool_path or tool
    try:
        run([start, "mcp", "remove", NAME, *scope], capture_output=True, text=True, timeout=60)  # so a re-run updates it
        done = run([start, *add_command(client, argv)[1:]], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"Couldn't run {tool}: {e}. Run `zatopek connect {client}` for the manual steps."
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or ["no reason given"]
        return False, f"{tool} refused ({detail[0][:160]}). Run `zatopek connect {client}` for the manual steps."
    return True, f"Connected {label}."


def unregister(client: str, run=subprocess.run, tool_path: str | None = None) -> bool:
    """Take Zatopek out of an AI app's list of servers. False when it wasn't there or the app refused."""
    tool, _ = APPS[client]
    scope = ["--scope", "user"] if client == "claude" else []
    try:
        done = run([tool_path or tool, "mcp", "remove", NAME, *scope], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _json_entry(command: list[str]) -> str:
    entry = {"mcpServers": {NAME: {"command": command[0], "args": command[1:]}}}
    return json.dumps(entry, indent=2)


def _indent(text: str, by: str = "    ") -> str:
    return "\n".join(by + line for line in text.splitlines())


def guide(home: Path, client: str | None = None, command: str | None = None) -> str:
    argv = server_command(home, command)
    line = command_line(argv)
    toml_args = ", ".join(json.dumps(arg) for arg in argv[1:])
    sections = {
        "claude": f"""\
== Claude ==
Claude Code, in a terminal:
    claude mcp add {NAME} --scope user -- {line}

Claude Desktop: open Settings > Developer > Edit Config and add this to the file, then restart the app:
{_indent(_json_entry(argv))}

From your phone: type /remote-control in Claude Code, then open the Code tab in the Claude app
and pick the session. The coach still runs on this computer, so it has to stay on and awake.""",
        "chatgpt": f"""\
== ChatGPT ==
ChatGPT desktop app: open Settings > MCP servers, add a server, choose STDIO, and enter:
    {line}
Save and restart the app.

Codex, in a terminal (the desktop app and Codex share this setting):
    codex mcp add {NAME} -- {line}

Either way it is stored in ~/.codex/config.toml as:
    [mcp_servers.{NAME}]
    command = {json.dumps(argv[0])}
    args = [{toml_args}]

From your phone: in the ChatGPT desktop app, open Settings > Connections > Control this Mac or PC,
then open Codex in the ChatGPT mobile app. This computer has to stay on and awake.""",
        "gemini": f"""\
== Gemini ==
Antigravity CLI, in a terminal:
    agy mcp add {NAME} -- {line}

Or add this to ~/.gemini/config/mcp_config.json:
{_indent(_json_entry(argv))}

From your phone: type /remote-control in Antigravity, then open the link it prints in a browser
signed in to the same Google account. This computer has to stay on and awake.""",
        "other": f"""\
== Any other app that runs local MCP servers ==
Give it this command (transport: stdio):
    {line}

Most apps take it as JSON:
{_indent(_json_entry(argv))}""",
    }
    chosen = [client] if client else list(CLIENTS)
    parts = ["Zatopek runs on this computer. Your AI app starts it when it needs the coach, so there is "
             "nothing to host\nand no sign-in. Pick your app:", ""]
    for key in chosen:
        parts += [sections[key], ""]
    parts += [
        "Then open a new chat and say hello. The first time, the coach runs a short setup interview.",
        "Keep your app's approval prompt switched on for push_plan: that prompt is what stops a workout",
        "reaching your watch without you agreeing to it.",
    ]
    return "\n".join(parts)
