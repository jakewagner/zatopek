"""Tarpan workout syntax: one line of text describes one run.

Steps are joined with ``+`` and repeats are written ``Nx(...)``:

    3E + 4x(1I + 0.4JG) + 2E

The full reference is in ``reference/tarpan-syntax.md`` of a training repo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

CODES = ("E", "M", "T", "I", "R", "A", "JG", "TT", "Z1", "Z2", "Z3", "Z4", "Z5")


class TarpanError(ValueError):
    """A workout line that can't be parsed."""


@dataclass(frozen=True)
class Step:
    end: str  # "distance" (metres), "time" (seconds) or "lap.button"
    value: float | None
    code: str | None = None
    pace: int | None = None  # custom pace, seconds per km


@dataclass(frozen=True)
class Repeat:
    count: int
    steps: tuple[Step | Repeat, ...]


Node = Step | Repeat

_CODE = "|".join(sorted(CODES, key=len, reverse=True))
_PACE = r"\d{1,2}:\d{2}"
_STEP = re.compile(
    rf"^(?P<dur>\d+(?::\d{{2}}){{1,2}}|\d+(?:\.\d+)?)(?:(?P<code>{_CODE})|\[(?P<pace>{_PACE})\])$"
)
_REPEAT = re.compile(r"^(\d+)x\((.*)\)$")
_PROG = re.compile(rf"^PROG\[(\d+);({_PACE});({_PACE})\]$")


def parse_pace(text: str) -> int:
    """``"4:30"`` (minutes:seconds per km) -> 270 seconds."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m or int(m.group(2)) >= 60:
        raise TarpanError(f"Bad pace {text!r}, expected M:SS per km")
    secs = int(m.group(1)) * 60 + int(m.group(2))
    if secs == 0:
        raise TarpanError(f"Bad pace {text!r}, it can't be zero")
    return secs


def format_pace(secs: float) -> str:
    secs = int(round(secs))
    return f"{secs // 60}:{secs % 60:02d}"


def parse(expr: str) -> list[Node]:
    """Parse one Tarpan line into steps and repeats."""
    text = re.sub(r"\s+", "", expr)
    if not text:
        raise TarpanError("Empty workout")
    return _parse(text)


def _split(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise TarpanError(f"Unbalanced brackets in {text!r}")
        if ch == "+" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    if depth != 0:
        raise TarpanError(f"Unbalanced brackets in {text!r}")
    if any(not p for p in parts):
        raise TarpanError(f"Empty step in {text!r} (stray '+'?)")
    return parts


def _parse(text: str) -> list[Node]:
    out: list[Node] = []
    for term in _split(text):
        m = _REPEAT.match(term)
        if m:
            count = int(m.group(1))
            if count < 1:
                raise TarpanError(f"Repeat count must be at least 1: {term!r}")
            if not m.group(2):
                raise TarpanError(f"Empty repeat: {term!r}")
            out.append(Repeat(count, tuple(_parse(m.group(2)))))
            continue
        m = _PROG.match(term)
        if m:
            out.extend(_progression(int(m.group(1)), parse_pace(m.group(2)), parse_pace(m.group(3)), term))
            continue
        m = _STEP.match(term)
        if not m:
            raise TarpanError(f"Can't parse step {term!r}")
        end, value = _duration(m.group("dur"), term)
        pace = parse_pace(m.group("pace")) if m.group("pace") else None
        out.append(Step(end, value, m.group("code"), pace))
    return out


def _duration(dur: str, term: str) -> tuple[str, float | None]:
    if ":" in dur:
        parts = [int(p) for p in dur.split(":")]
        if any(p >= 60 for p in parts[1:]):
            raise TarpanError(f"Bad time in {term!r}")
        secs = 0
        for p in parts:
            secs = secs * 60 + p
        if secs == 0:
            raise TarpanError(f"Zero time in {term!r}; use 0 for a lap-button step")
        return "time", float(secs)
    km = float(dur)
    if km == 0:
        return "lap.button", None
    return "distance", round(km * 1000, 3)


def _progression(km: int, start: int, finish: int, term: str) -> list[Step]:
    """PROG[km; from; to] becomes one step per km, pace moving evenly from -> to."""
    if km < 1:
        raise TarpanError(f"Progression needs at least 1 km: {term!r}")
    steps = []
    for i in range(km):
        pace = start if km == 1 else round(start + (finish - start) * i / (km - 1))
        steps.append(Step("distance", 1000.0, pace=pace))
    return steps


def estimate(nodes: list[Node] | tuple[Node, ...], paces: dict[str, int], default: int = 375) -> tuple[float, float]:
    """Rough (minutes, km) for a workout. ``paces`` maps code -> seconds per km."""
    mins = km = 0.0
    for node in nodes:
        if isinstance(node, Repeat):
            m, k = estimate(node.steps, paces, default)
            mins += m * node.count
            km += k * node.count
            continue
        pace = node.pace or paces.get(node.code or "", default)
        if node.end == "distance":
            km += node.value / 1000
            mins += node.value / 1000 * pace / 60
        elif node.end == "time":
            mins += node.value / 60
            km += node.value / pace
    return mins, km


def codes_used(nodes: list[Node] | tuple[Node, ...]) -> list[str]:
    """Pace codes in a workout, in order of first appearance."""
    seen: list[str] = []
    for node in nodes:
        found = codes_used(node.steps) if isinstance(node, Repeat) else [node.code] if node.code else []
        for code in found:
            if code not in seen:
                seen.append(code)
    return seen
