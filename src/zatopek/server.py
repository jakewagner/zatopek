"""Zatopek as an MCP server.

The athlete points the AI app they already use at this server, and that AI becomes the coach.
The server holds the training repo and the Garmin connection; it never calls a model itself, so
it needs no model API key.

The tools are the same short list the built-in coach gets (see ``coach/tools.py``), plus
``start_session``, which hands the AI its instructions and tells it when the athlete still
needs the first-time setup.
"""
from __future__ import annotations

import ipaddress
from datetime import datetime
from pathlib import Path
from typing import Annotated, Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__, config, onboarding
from .coach.models import ToolCall
from .coach.tools import GARMIN_COMMANDS, SPECS, Toolbox

INSTRUCTIONS = """\
This server is one athlete's running coach workspace (Zatopek): their training plans and logs as \
plain text files, and their Garmin account. You are their coach.

Call start_session before anything else in every conversation, including when the athlete only \
says hello. It returns your coaching instructions, the athlete's profile, the current date in \
their timezone, and whether the first-time setup still has to be done. If setup is not finished, \
run it before anything else.

The files on this server are your only memory between conversations: write down anything worth \
keeping. Never send a plan to Garmin unless the athlete has seen the sessions and said yes in \
this conversation.\
"""

SETUP_NOTE = ("\n\n[Note from Zatopek: the first-time setup is not finished. If you have not called "
              "start_session in this conversation, call it now and follow the setup steps.]")

_DESCRIPTIONS = {spec.name: spec.description for spec in SPECS}
_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
_READ_GARMIN = ToolAnnotations(read_only_hint=True, open_world_hint=True)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)

PathArg = Annotated[str, Field(description="Path inside the training repo, e.g. plans/2027-03-01_week03.md")]


def build(home: Path | str, *, run=None, connect=None, now: Callable[[], datetime] | None = None,
          env=None) -> MCPServer:
    """An MCP server for the training repo at ``home``. The keyword arguments are for tests."""
    cfg = config.load(home)
    root = cfg.root
    extra = {key: value for key, value in (("run", run), ("connect", connect)) if value is not None}
    toolbox = Toolbox(cfg, confirm=lambda question: True, **extra)  # push_plan below does the asking
    server = MCPServer("zatopek", title="Zatopek running coach", instructions=INSTRUCTIONS, version=__version__)

    def call(name: str, **arguments) -> str:
        text, is_error = toolbox.run(ToolCall("mcp", name, arguments))
        if is_error:
            raise ToolError(text)
        return text + (SETUP_NOTE if onboarding.unfinished(root) else "")

    @server.tool(title="Start a coaching session", annotations=_READ, structured_output=False)
    def start_session() -> str:
        """Call this first in every conversation. Returns your coaching instructions, the athlete's
        profile, the current date and time in their timezone, whether Garmin is connected, and the
        first-time setup steps if the athlete is new."""
        return onboarding.briefing(config.load(root), now() if now else None, env)

    @server.tool(title="List files", description=_DESCRIPTIONS["list_files"], annotations=_READ, structured_output=False)
    def list_files(path: Annotated[str, Field(description="Folder to list. Use . for the top level.")] = ".") -> str:
        return call("list_files", path=path)

    @server.tool(title="Read a file", description=_DESCRIPTIONS["read_file"], annotations=_READ, structured_output=False)
    def read_file(path: PathArg) -> str:
        return call("read_file", path=path)

    @server.tool(title="Write a file", description=_DESCRIPTIONS["write_file"], annotations=_WRITE, structured_output=False)
    def write_file(path: PathArg, content: Annotated[str, Field(description="The complete new file content.")]) -> str:
        return call("write_file", path=path, content=content)

    @server.tool(title="Edit a file", description=_DESCRIPTIONS["edit_file"], structured_output=False,
                 annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def edit_file(path: PathArg, old: Annotated[str, Field(description="Exact text to replace. Must appear once.")],
                  new: Annotated[str, Field(description="Text to put in its place.")]) -> str:
        return call("edit_file", path=path, old=old, new=new)

    @server.tool(title="Check a week plan", description=_DESCRIPTIONS["check_plan"], annotations=_READ,
                 structured_output=False)
    def check_plan(path: PathArg) -> str:
        return call("check_plan", path=path)

    @server.tool(title="Send a week plan to Garmin", structured_output=False,
                 annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True,
                                             open_world_hint=True))
    def push_plan(path: PathArg, confirmed: Annotated[bool, Field(
            description="false shows what would be sent and sends nothing. Set true only after the athlete "
                        "has seen that list and said yes in this conversation.")] = False) -> str:
        """Upload and schedule a week plan's sessions on the athlete's Garmin calendar and watch,
        replacing what was sent for that plan before. Call it with confirmed=false first, show the
        athlete the sessions, and call it again with confirmed=true only once they agree."""
        if not confirmed:
            return (call("check_plan", path=path) + "\n\nNothing has been sent. Show the athlete these sessions. "
                    "If they say yes, call push_plan again with confirmed=true.")
        return call("push_plan", path=path)

    @server.tool(title="List scheduled Garmin workouts", description=_DESCRIPTIONS["garmin_scheduled"],
                 annotations=_READ_GARMIN, structured_output=False)
    def garmin_scheduled(months: Annotated[int, Field(ge=1, le=12, description="How many months ahead to look.")] = 1) -> str:
        return call("garmin_scheduled", months=months)

    @server.tool(title="Read Garmin data", description=_DESCRIPTIONS["garmin_data"], annotations=_READ_GARMIN,
                 structured_output=False)
    def garmin_data(command: Annotated[str, Field(description="One of: " + ", ".join(GARMIN_COMMANDS))],
                    args: Annotated[list[str], Field(description="Options for the command.")] = []) -> str:  # noqa: B006
        return call("garmin_data", command=command, args=list(args))

    @server.tool(title="Save changes", description=_DESCRIPTIONS["save_changes"], structured_output=False,
                 annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
    def save_changes(message: Annotated[str, Field(description="What changed and why, in one line.")]) -> str:
        return call("save_changes", message=message)

    @server.prompt(title="First-time setup")
    def setup() -> str:
        """Run (or re-run) the first-time setup interview."""
        return ("Call start_session, then take me through the first-time setup from reference/setup.md, "
                "even if my profile is already filled in. Ask a few questions at a time.")

    @server.prompt(title="Review the week")
    def review_week() -> str:
        """Review the training week and plan the next one."""
        return "Call start_session, then review the week with me by following reference/weekly-review.md."

    return server


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def serve(home: Path | str, *, http: bool = False, host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the server until it is stopped: over stdin/stdout, or over HTTP on this machine."""
    if http and not is_loopback(host):
        # Sign-in isn't built yet, and this server can read health data and change a Garmin calendar.
        raise config.ConfigError(
            f"Refusing to listen on {host}: the server has no sign-in yet, so it only accepts "
            "connections from this machine (127.0.0.1).")
    server = build(home)
    if http:
        server.run("streamable-http", host=host, port=port)
    else:
        server.run("stdio")
