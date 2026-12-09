"""Read the schedule out of a week plan file.

A plan is a markdown file with one or more fenced ``garmin`` blocks. Each line is
``date | session name | workout``, where the workout is Tarpan or an ``@marker``:

    ```garmin
    2027-03-02 | Easy + strides | 8E + 4x(0:20R + 1:40JG)
    2027-03-03 | Strength       | @strength
    ```
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path


class PlanError(ValueError):
    """A plan file with a schedule line that can't be read."""


@dataclass(frozen=True)
class Row:
    date: str
    name: str
    body: str
    source: str = ""
    line: int = 0

    @property
    def key(self) -> str:
        return f"{self.date}|{self.name}"

    @property
    def marker(self) -> str | None:
        return self.body[1:] if self.body.startswith("@") else None

    @property
    def where(self) -> str:
        return f"{self.source}:{self.line}" if self.source else f"line {self.line}"


def read_plan(path: Path | str) -> list[Row]:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise PlanError(f"Can't read {path}: {e.strerror or e}") from e
    rows: list[Row] = []
    inside = False
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not inside:
            inside = line == "```garmin"
            continue
        if line.startswith("```"):
            inside = False
            continue
        if not line or line.startswith("#"):
            continue
        where = f"{path}:{number}"
        parts = [p.strip() for p in line.split("|", 2)]
        if len(parts) != 3 or not all(parts):
            raise PlanError(f"{where}: expected `date | name | workout`, got {line!r}")
        day, name, body = parts
        try:
            date.fromisoformat(day)
        except ValueError:
            raise PlanError(f"{where}: bad date {day!r}, expected YYYY-MM-DD") from None
        rows.append(Row(day, name, body, str(path), number))
    if inside:
        raise PlanError(f"{path}: the ```garmin block is never closed")
    seen: dict[str, Row] = {}
    for row in rows:
        if row.key in seen:
            raise PlanError(f"{row.where}: {row.name!r} appears twice on {row.date} "
                            f"(first at line {seen[row.key].line}); give them different names")
        seen[row.key] = row
    return rows


def parse_rows(rows: list[Row], markers) -> dict[str, list]:
    """Parse every run in ``rows`` and check every marker exists. Returns {row.key: steps}."""
    from .tarpan import TarpanError, parse

    known = list(markers)
    parsed: dict[str, list] = {}
    for row in rows:
        if row.marker is not None:
            if row.marker not in known:
                have = ", ".join(f"@{k}" for k in known) or "none defined"
                raise PlanError(f"{row.where}: unknown marker @{row.marker} (zatopek.toml has: {have})")
            continue
        try:
            parsed[row.key] = parse(row.body)
        except TarpanError as e:
            raise PlanError(f"{row.where}: {e}") from e
    return parsed
