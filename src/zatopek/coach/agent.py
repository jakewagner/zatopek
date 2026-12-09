"""The built-in coach: a model, the training repo, and a short list of allowed actions.

One ``Coach`` is one conversation. Its instructions and tools are fixed when it starts and its
history only ever grows, apart from one deliberate trim when it gets long. Models that keep
their reasoning between turns (Claude) rely on that; it also keeps prompt caching working.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from ..config import Config
from .models import Model, ModelError
from .tools import SPECS, Toolbox

INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md")
MAX_STEPS = 30  # model calls in one turn before the coach stops and reports back
KEEP_TURNS = 30  # athlete messages kept before older ones are dropped

PREAMBLE = """\
You are an athlete's running coach, running inside Zatopek. The athlete talks to you in a chat, \
often from a phone, so keep replies short and plain: no headings or tables unless they ask.

The training repo's own instructions follow below. They are written for a coach with a terminal. \
You have tools instead: where the instructions name a `zatopek` or `gc-personal` command, use the \
matching tool (check_plan, push_plan, garmin_scheduled, garmin_data), and use save_changes where \
they say to commit. You can read and write only inside the training repo.

Each message from the athlete starts with the time it was sent, in their timezone. The training \
repo is your only memory between conversations, so anything worth remembering goes in its files.

# Training repo instructions

"""


def load_instructions(cfg: Config) -> str:
    for name in INSTRUCTION_FILES:
        path = cfg.root / name
        if path.is_file():
            text = path.read_text(encoding="utf-8").strip()
            if text and not text.startswith("@"):  # a bare "@AGENTS.md" just points at the other file
                return text
    return ("(This training repo has no AGENTS.md yet. Tell the athlete to run `zatopek init`, "
            "then help as best you can.)")


class Coach:
    def __init__(self, cfg: Config, model: Model, confirm: Callable[[str], bool], *,
                 toolbox: Toolbox | None = None, history: list[dict] | None = None,
                 now: Callable[[], datetime] | None = None, on_tool: Callable[[str], None] | None = None):
        self.cfg = cfg
        self.model = model
        self.toolbox = toolbox or Toolbox(cfg, confirm)
        self.history: list[dict] = history if history is not None else []
        self.system = PREAMBLE + load_instructions(cfg)  # frozen for the life of the conversation
        self._now = now or (lambda: datetime.now(ZoneInfo(cfg.timezone)))
        self._on_tool = on_tool or (lambda name: None)

    def send(self, text: str) -> str:
        """One athlete message in, the coach's reply out. Tool calls happen in between."""
        self._trim()
        stamp = self._now().strftime("%a %Y-%m-%d %H:%M")
        self.history.append({"role": "user", "content": f"[{stamp}] {text}"})
        for _ in range(MAX_STEPS):
            try:
                reply = self.model.complete(self.system, self.history, SPECS)
            except ModelError:
                # Leave the history well formed so the next message can go through.
                self._note("(The reply failed to arrive.)")
                raise
            if reply.stop == "refusal":
                return self._note("The model declined to answer that. Try rephrasing it.")
            if reply.stop == "length":
                return self._note((reply.text + "\n\n" if reply.text else "")
                                  + "(The reply was cut off for length. Ask me to continue, or for less at once.)")
            self.history.append(reply.as_history())
            if not reply.tool_calls:
                return reply.text
            for call in reply.tool_calls:  # every call of the round is answered before the model runs again
                self._on_tool(call.name)
                content, is_error = self.toolbox.run(call)
                self.history.append({"role": "tool", "id": call.id, "name": call.name,
                                     "content": content, "is_error": is_error})
        return self._note(f"(I stopped after {MAX_STEPS} steps without finishing. Tell me how to carry on.)")

    def reset(self) -> None:
        """Start a fresh conversation. The training repo keeps everything that matters."""
        self.history.clear()
        self.system = PREAMBLE + load_instructions(self.cfg)

    def _note(self, text: str) -> str:
        self.history.append({"role": "assistant", "text": text, "tool_calls": [], "provider": "", "raw": None})
        return text

    def _trim(self) -> None:
        """Drop the oldest turns once the conversation is long.

        Done rarely and in one big step, because any cut resets the prompt cache. Provider copies
        of the remaining turns are dropped too: Claude's reasoning blocks are only valid in the
        exact conversation that produced them, so they can't be replayed after a cut. The text
        and tool calls of those turns are kept.
        """
        starts = [i for i, entry in enumerate(self.history) if entry["role"] == "user"]
        if len(starts) <= KEEP_TURNS:
            return
        del self.history[:starts[-(KEEP_TURNS // 2)]]
        for entry in self.history:
            if entry["role"] == "assistant":
                entry["raw"] = None
