"""First-run setup: the starter files, and working out whether an athlete has been set up yet."""
from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from . import garmin
from .config import CONFIG_NAME, Config

SCAFFOLD = Path(__file__).resolve().parent / "scaffold"
RENAME = {"gitignore": ".gitignore"}  # stored without the dot so packaging keeps it
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md")
SETUP_GUIDE = "reference/setup.md"
PERSONAL_KEY_ENV = "GARMIN_PERSONAL_API_KEY"
PERSONAL_KEY_FILE = "~/.config/garmin/connect-personal-api-key"

_TODO_FIELD = re.compile(r"^- \*\*(.+?):\*\*.*\bTODO\b", re.M)


def create(dest: Path, out: Callable[[str], None] = print) -> tuple[int, int]:
    """Copy the starter files into ``dest``. Existing files are never overwritten."""
    dest.mkdir(parents=True, exist_ok=True)
    made = kept = 0
    for src in sorted(SCAFFOLD.rglob("*")):
        if src.is_dir() or "__pycache__" in src.parts:
            continue
        rel = src.relative_to(SCAFFOLD)
        target = dest / rel.with_name(RENAME.get(rel.name, rel.name))
        if target.exists():
            out(f"  kept     {target} (already there)")
            kept += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
        out(f"  created  {target}")
        made += 1
    return made, kept


def instructions(root: Path) -> str | None:
    """The coach's instructions from the training repo, or None when there are none."""
    for name in INSTRUCTION_FILES:
        path = root / name
        if path.is_file():
            text = path.read_text(encoding="utf-8").strip()
            if text and not text.startswith("@"):  # "@AGENTS.md" only points at the other file
                return text
    return None


def unfinished(root: Path) -> list[str]:
    """What setup still has to do. Empty when the athlete has been set up."""
    text = instructions(root)
    if text is None:
        return ["coach instructions (AGENTS.md is missing; `zatopek init` restores it)"]
    return [name for name in _TODO_FIELD.findall(text)]


def setup_guide(root: Path) -> str:
    """The setup steps: the repo's own copy if it has one, else the one shipped with zatopek."""
    for path in (root / SETUP_GUIDE, SCAFFOLD / SETUP_GUIDE):
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
    return "Interview the athlete, fill in their profile in AGENTS.md, and set their targets in zatopek.toml."


def garmin_status(env=None) -> dict[str, bool]:
    """Whether Garmin credentials are present. This doesn't prove they still work."""
    env = os.environ if env is None else env
    reading = bool(env.get(PERSONAL_KEY_ENV)) or Path(PERSONAL_KEY_FILE).expanduser().is_file()
    store = env.get(garmin.TOKENS_ENV) or garmin.DEFAULT_TOKENS
    if store.lstrip().startswith("{") or len(store) > 512:  # the token JSON itself
        pushing = True
    else:
        folder = Path(store).expanduser()
        pushing = folder.is_file() or (folder / "garmin_tokens.json").is_file()
    return {"reading": reading, "pushing": pushing}


def briefing(cfg: Config, now: datetime | None = None, env=None) -> str:
    """Everything a coach needs at the start of a conversation, as text."""
    try:
        zone = ZoneInfo(cfg.timezone)
    except Exception:
        zone = ZoneInfo("UTC")
    if now is None:
        now = datetime.now(zone)
    elif now.tzinfo is not None:
        now = now.astimezone(zone)
    status = garmin_status(env)
    lines = [
        f"Now: {now:%A %Y-%m-%d %H:%M} ({cfg.timezone}).",
        "Garmin, reading data: " + ("credentials found." if status["reading"]
                                    else "NOT connected. No Personal API key was found."),
        "Garmin, pushing workouts: " + ("credentials found." if status["pushing"]
                                        else "NOT connected. No saved login was found."),
    ]
    if not all(status.values()):
        lines.append("Tell the athlete what is missing; reference/garmin-setup.md has the steps.")
    todo = unfinished(cfg.root)
    if todo:
        lines += [
            "",
            "SETUP IS NOT FINISHED. This athlete is new. Before anything else, run the first-time "
            "setup below, whatever their first message says. If they asked for something, tell them "
            "you'll get to it right after setup.",
            "Still to fill in: " + ", ".join(todo) + ".",
            "",
            setup_guide(cfg.root),
        ]
    else:
        lines += ["", "Setup is done. The athlete's profile is in the instructions below."]
    lines += ["", "# Training repo instructions", "", instructions(cfg.root) or
              f"(None found. Run `zatopek init` in {cfg.root} to restore AGENTS.md.)"]
    return "\n".join(lines)


def is_empty(folder: Path) -> bool:
    """True when the folder is missing or holds nothing but hidden entries (such as lost+found or .git)."""
    if not folder.exists():
        return True
    return folder.is_dir() and not any(not p.name.startswith(".") and p.name != "lost+found" for p in folder.iterdir())


__all__ = ["CONFIG_NAME", "briefing", "create", "garmin_status", "instructions", "is_empty", "setup_guide", "unfinished"]
