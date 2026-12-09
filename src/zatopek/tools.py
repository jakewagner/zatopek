"""What the coach is allowed to do.

The coach gets a short list of actions and nothing else: no shell, no network of its own, and
no file access outside the training repo. Anything that changes the athlete's Garmin account
goes through ``confirm`` first.
"""
from __future__ import annotations

import re
import subprocess
from datetime import date
from pathlib import Path
from dataclasses import dataclass
from typing import Callable

from . import config, connect, garmin
from .plan import PlanError, parse_rows, read_plan
from .tarpan import TarpanError

MAX_RESULT = 40_000  # characters of tool output handed back to the model
WRITABLE = (".md",)  # plus zatopek.toml, which is validated on every write
PROTECTED = ("garmin/pushed.json",)

# Read-only commands of Garmin's official Personal API client.
GARMIN_COMMANDS = (
    "activities", "activity", "activity-types", "activity-workouts", "sleep", "sleep-summaries",
    "hrv", "hrv-summaries", "body-battery", "stress", "heart-rate", "heart-rate-zones", "vo2-max",
    "daily-summaries", "steps", "weight-measurements", "fitness-age", "spo2", "hydration",
    "profile-settings", "wellness-activity-summaries", "menstrual-cycle-summary", "menstrual-cycle-day-view",
)
_ARG = re.compile(r"^[A-Za-z0-9_.:,=+\-]{1,64}$")
_BLOCKED_ARG = re.compile(r"^--?(api-key|bearer|output|o$|out)", re.I)


class ToolError(Exception):
    """A tool refused or failed. The message goes back to the model so it can correct itself."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema for the arguments


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None when the arguments were not valid JSON
    error: str = ""


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


_PATH = {"type": "string", "description": "Path inside the training repo, e.g. plans/2027-03-01_week03.md"}

SPECS = [
    ToolSpec("list_files", "List the files and folders in a folder of the training repo.",
             _schema({"path": {"type": "string", "description": "Folder to list. Use . for the top level."}}, ["path"])),
    ToolSpec("read_file", "Read a text file from the training repo.", _schema({"path": _PATH}, ["path"])),
    ToolSpec("write_file",
             "Create or replace a markdown file, or zatopek.toml, in the training repo. Use it for new plans "
             "and logs. zatopek.toml is checked on every write and a broken version is rejected.",
             _schema({"path": _PATH, "content": {"type": "string", "description": "The complete new file content."}},
                     ["path", "content"])),
    ToolSpec("edit_file",
             "Replace one exact piece of text in a file. `old` must appear exactly once; include enough "
             "surrounding text to make it unique. Prefer this to write_file for small changes.",
             _schema({"path": _PATH, "old": {"type": "string"}, "new": {"type": "string"}}, ["path", "old", "new"])),
    ToolSpec("check_plan",
             "Parse a week plan and show every step with the alert it gets on the watch. Run it after each "
             "change to a plan. It sends nothing to Garmin.",
             _schema({"path": _PATH}, ["path"])),
    ToolSpec("push_plan",
             "Upload and schedule a week plan's sessions on the athlete's Garmin calendar, replacing what was "
             "pushed for that plan before. The athlete is asked to confirm first; if they decline, nothing is sent.",
             _schema({"path": _PATH}, ["path"])),
    ToolSpec("garmin_scheduled", "List the workouts scheduled on the athlete's Garmin calendar from today forward.",
             _schema({"months": {"type": "integer", "description": "How many months ahead to look, 1 to 12."}}, ["months"])),
    ToolSpec("garmin_data",
             "Read the athlete's own Garmin data through Garmin's official read-only API. `command` is one of: "
             + ", ".join(GARMIN_COMMANDS) + ". `args` are that command's options, e.g. "
             '["--start-date", "2027-03-01", "--end-date", "2027-03-07"], ["--limit", "10"] or ["--date", "2027-03-01"]. '
             'Pass ["--help"] to see a command\'s options.',
             _schema({"command": {"type": "string", "enum": list(GARMIN_COMMANDS)},
                      "args": {"type": "array", "items": {"type": "string"}}}, ["command", "args"])),
    ToolSpec("save_changes",
             "Commit every change in the training repo to git, with a short message saying what changed and why.",
             _schema({"message": {"type": "string"}}, ["message"])),
]


def _clip(text: str) -> str:
    if len(text) <= MAX_RESULT:
        return text
    return (text[:MAX_RESULT] + f"\n\n[Cut here: {len(text) - MAX_RESULT} more characters were not shown. "
            "Ask for a narrower range to see the rest.]")


def _run(argv: list[str], cwd: Path, timeout: int = 90) -> tuple[int, str]:
    """Run a fixed command (never through a shell). Returns (exit code, combined output)."""
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"Timed out after {timeout} seconds."
    except OSError as e:
        return 127, f"Couldn't run {argv[0]}: {e.strerror or e}"
    return done.returncode, (done.stdout + done.stderr).strip()


class Toolbox:
    def __init__(self, cfg: config.Config, confirm: Callable[[str], bool], run=_run, connect=None):
        self.root = cfg.root.resolve()
        self.confirm = confirm
        self._run = run
        self._connect = connect or garmin.connect

    # ----- dispatch -----
    def run(self, call: ToolCall) -> tuple[str, bool]:
        """Run one tool call. Returns (text for the model, is_error)."""
        if call.arguments is None:
            return f"The arguments were not valid JSON ({call.error}). Send the call again.", True
        handler = getattr(self, f"_{call.name}", None)
        spec = next((s for s in SPECS if s.name == call.name), None)
        if handler is None or spec is None:
            return f"There is no tool named {call.name!r}.", True
        try:
            args = self._validate(spec, call.arguments)
            return _clip(handler(**args)), False
        except ToolError as e:
            return str(e), True
        except (PlanError, TarpanError, config.ConfigError) as e:
            return str(e), True
        except Exception as e:  # a tool must never take the conversation down
            return f"{call.name} failed: {e.__class__.__name__}: {e}", True

    @staticmethod
    def _validate(spec: ToolSpec, arguments: dict) -> dict:
        props, required = spec.parameters["properties"], spec.parameters["required"]
        unknown = [k for k in arguments if k not in props]
        missing = [k for k in required if k not in arguments]
        if unknown or missing:
            raise ToolError(f"{spec.name}: " + "; ".join(filter(None, [
                f"missing {', '.join(missing)}" if missing else "",
                f"unknown {', '.join(unknown)}" if unknown else ""])))
        kinds = {"string": str, "integer": int, "array": list}
        for key, value in arguments.items():
            want = kinds[props[key]["type"]]
            if not isinstance(value, want) or isinstance(value, bool):
                raise ToolError(f"{spec.name}: {key} must be a {props[key]['type']}")
        return arguments

    # ----- paths -----
    def _path(self, path: str, must_exist: bool = True) -> Path:
        if not path or "\x00" in path:
            raise ToolError("Give a path inside the training repo.")
        target = (self.root / path).resolve()
        if target != self.root and self.root not in target.parents:
            raise ToolError(f"{path} is outside the training repo.")
        rel = target.relative_to(self.root)
        if any(part.startswith(".") for part in rel.parts):
            raise ToolError(f"{path} is a hidden file or folder, which the coach doesn't touch.")
        if must_exist and not target.exists():
            raise ToolError(f"{path} doesn't exist.")
        return target

    def _writable(self, path: str) -> Path:
        target = self._path(path, must_exist=False)
        rel = target.relative_to(self.root).as_posix()
        if rel in PROTECTED:
            raise ToolError(f"{rel} is managed by zatopek and can't be edited by hand.")
        if rel != config.CONFIG_NAME and target.suffix.lower() not in WRITABLE:
            raise ToolError(f"The coach only writes markdown files and {config.CONFIG_NAME}, not {rel}.")
        if target.is_dir():
            raise ToolError(f"{rel} is a folder.")
        return target

    def _store(self, target: Path, content: str) -> None:
        """Write a file. A zatopek.toml that no longer loads is put back as it was."""
        before = target.read_text(encoding="utf-8") if target.exists() else None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        if target.name == config.CONFIG_NAME and target.parent == self.root:
            try:
                config.load(self.root)
            except config.ConfigError as e:
                if before is None:
                    target.unlink()
                else:
                    target.write_text(before, encoding="utf-8")
                raise ToolError(f"That version of {config.CONFIG_NAME} is invalid, so it was not saved. {e}") from e

    # ----- tools -----
    def _list_files(self, path: str) -> str:
        folder = self._path(path)
        if not folder.is_dir():
            raise ToolError(f"{path} is a file, not a folder.")
        names = sorted(p.name + ("/" if p.is_dir() else "") for p in folder.iterdir() if not p.name.startswith("."))
        return "\n".join(names) or "(empty)"

    def _read_file(self, path: str) -> str:
        target = self._path(path)
        if target.is_dir():
            raise ToolError(f"{path} is a folder. Use list_files.")
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise ToolError(f"{path} is not a text file.") from None

    def _write_file(self, path: str, content: str) -> str:
        target = self._writable(path)
        existed = target.exists()
        self._store(target, content)
        return f"{'Replaced' if existed else 'Created'} {target.relative_to(self.root).as_posix()}."

    def _edit_file(self, path: str, old: str, new: str) -> str:
        target = self._writable(path)
        if not target.exists():
            raise ToolError(f"{path} doesn't exist. Use write_file to create it.")
        text = target.read_text(encoding="utf-8")
        count = text.count(old) if old else 0
        if count != 1:
            raise ToolError(f"`old` must appear exactly once in {path}; it appears {count} times.")
        self._store(target, text.replace(old, new, 1))
        return f"Edited {target.relative_to(self.root).as_posix()}."

    def _describe_plan(self, path: str) -> tuple[config.Config, list, str]:
        target = self._path(path)
        cfg = config.load(self.root)  # reload: the coach may have just changed the targets
        rows = read_plan(target)
        if not rows:
            raise ToolError(f"{path} has no ```garmin block with sessions.")
        parsed = parse_rows(rows, cfg.markers)
        lines = []
        for row in rows:
            lines.append(f"{row.date}  {row.name}  [{row.body}]")
            if row.marker is not None:
                marker = cfg.markers[row.marker]
                lines.append(f"  {marker.minutes} min marker: {marker.name}")
            else:
                lines += garmin.describe(parsed[row.key], cfg)
        return cfg, rows, "\n".join(lines)

    def _check_plan(self, path: str) -> str:
        return self._describe_plan(path)[2]

    def _push_plan(self, path: str) -> str:
        cfg, rows, summary = self._describe_plan(path)
        sessions = "\n".join(f"  {row.date}  {row.name}" for row in rows)
        if not self.confirm(f"Send these {len(rows)} sessions from {path} to your Garmin calendar?\n{sessions}"):
            return "The athlete declined, so nothing was sent to Garmin."
        log: list[str] = []
        garmin.push(rows, cfg, self._connect(), log.append)
        return "\n".join(log)

    def _garmin_scheduled(self, months: int) -> str:
        if not 1 <= months <= 12:
            raise ToolError("months must be between 1 and 12.")
        items = garmin.scheduled(self._connect(), date.today(), months)
        return "\n".join(f'{item["date"]}  {item.get("title")}' for item in items) or "Nothing is scheduled."

    def _garmin_data(self, command: str, args: list) -> str:
        if command not in GARMIN_COMMANDS:
            raise ToolError(f"Unknown command {command!r}. Use one of: {', '.join(GARMIN_COMMANDS)}")
        for arg in args:
            if not isinstance(arg, str) or not _ARG.match(arg) or _BLOCKED_ARG.match(arg):
                raise ToolError(f"Argument {arg!r} isn't allowed.")
        program = connect.installed("gc-personal")
        if not program:
            raise ToolError("gc-personal is not installed, so Garmin data can't be read.")
        code, output = self._run([program, "--quiet", command, *args], self.root)
        if code != 0:
            raise ToolError(f"gc-personal {command} failed: {output[-1500:] or 'no output'}")
        return output or "(no data)"

    def _save_changes(self, message: str) -> str:
        if not (self.root / ".git").exists():
            return "This training repo is not a git repository, so there is nothing to commit to."
        message = " ".join(message.split())[:200] or "Update training repo"
        code, output = self._run(["git", "add", "-A"], self.root)
        if code != 0:
            raise ToolError(f"git add failed: {output[-500:]}")
        code, output = self._run(["git", "diff", "--cached", "--quiet"], self.root)
        if code == 0:
            return "Nothing has changed since the last commit."
        # Most runners have never told git who they are, and it refuses to commit until they do.
        unnamed = self._run(["git", "config", "user.email"], self.root)[0] != 0
        identity = ["-c", "user.name=Zatopek coach", "-c", "user.email=coach@zatopek.invalid"] if unnamed else []
        code, output = self._run(["git", *identity, "commit", "-q", "-m", message], self.root)
        if code != 0:
            raise ToolError(f"git commit failed: {output[-500:]}")
        return f"Committed: {message}"
