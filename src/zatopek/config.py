"""Load ``zatopek.toml``, the per-athlete settings for a training repo."""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .tarpan import CODES, TarpanError, parse_pace

CONFIG_NAME = "zatopek.toml"
HOME_ENV = "ZATOPEK_HOME"

# Fallback paces (seconds per km) for duration estimates when a code has no pace target.
DEFAULT_ESTIMATES = {"E": 375, "A": 375, "JG": 400, "M": 320, "T": 300, "I": 290, "R": 260, "TT": 295}
SPORTS = {"running": 1, "strength_training": 5}


class ConfigError(ValueError):
    """A missing or invalid zatopek.toml."""


@dataclass(frozen=True)
class Marker:
    """A non-run session (strength, mobility) that only needs a slot on the calendar."""
    key: str
    name: str
    minutes: int
    note: str = ""
    sport: str = "strength_training"
    after_run: bool = False


@dataclass(frozen=True)
class CalendarConfig:
    name: str = "Training"
    run_weekday: tuple[int, int] = (7, 0)
    run_weekend: tuple[int, int] = (10, 0)
    marker_time: tuple[int, int] = (18, 0)
    uid_suffix: str = "@zatopek"


@dataclass(frozen=True)
class Config:
    root: Path
    timezone: str = "UTC"
    hr: dict[str, tuple[int, int]] = field(default_factory=dict)  # bpm (low, high)
    pace: dict[str, tuple[int, int]] = field(default_factory=dict)  # s/km (fast, slow)
    custom_pace_tolerance: int = 5  # +/- seconds around an inline [M:SS] pace
    estimates: dict[str, int] = field(default_factory=dict)
    markers: dict[str, Marker] = field(default_factory=dict)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    coach: dict[str, str] = field(default_factory=dict)  # provider, model, base_url, effort

    @property
    def state_path(self) -> Path:
        return self.root / "garmin" / "pushed.json"

    def estimate_paces(self) -> dict[str, int]:
        """Seconds per km per code: explicit estimates, then pace-target midpoints, then defaults."""
        paces = dict(DEFAULT_ESTIMATES)
        paces.update({code: (fast + slow) // 2 for code, (fast, slow) in self.pace.items()})
        paces.update(self.estimates)
        return paces


def find_home(start: Path | None = None) -> Path:
    """The training repo: $ZATOPEK_HOME, or the nearest parent folder holding zatopek.toml."""
    env = os.environ.get(HOME_ENV)
    if env:
        home = Path(env).expanduser()
        if not (home / CONFIG_NAME).is_file():
            raise ConfigError(f"${HOME_ENV} is {home}, but there is no {CONFIG_NAME} in it")
        return home
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / CONFIG_NAME).is_file():
            return folder
    raise ConfigError(f"No {CONFIG_NAME} found here or in any parent folder. Run `zatopek init` to create one.")


def load(home: Path | None = None) -> Config:
    root = Path(home).expanduser() if home else find_home()
    path = root / CONFIG_NAME
    if not path.is_file():
        raise ConfigError(f"No {CONFIG_NAME} in {root}. Run `zatopek init` to create one.")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    try:
        return _build(root, data)
    except (ConfigError, TarpanError) as e:
        raise ConfigError(f"{path}: {e}") from e


def _build(root: Path, data: dict) -> Config:
    tz = data.get("timezone", "UTC")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as e:
        raise ConfigError(f"unknown timezone {tz!r}") from e

    targets = data.get("targets", {})
    hr = {_code(c, "targets.hr"): _hr_range(c, v) for c, v in targets.get("hr", {}).items()}
    pace = {_code(c, "targets.pace"): _pace_range(c, v) for c, v in targets.get("pace", {}).items()}
    both = sorted(set(hr) & set(pace))
    if both:
        raise ConfigError(f"{', '.join(both)} has both a heart rate and a pace target; pick one")

    estimates = {_code(c, "estimates"): parse_pace(str(v)) for c, v in data.get("estimates", {}).items()}
    markers = {key: _marker(key, spec) for key, spec in data.get("markers", {}).items()}

    tolerance = data.get("custom_pace_tolerance", 5)
    if not isinstance(tolerance, int) or isinstance(tolerance, bool) or tolerance < 0:
        raise ConfigError("custom_pace_tolerance must be a whole number of seconds")

    return Config(root=root, timezone=tz, hr=hr, pace=pace, custom_pace_tolerance=tolerance,
                  estimates=estimates, markers=markers, calendar=_calendar(data.get("calendar", {})),
                  coach=_coach(data.get("coach", {})))


COACH_KEYS = ("provider", "model", "base_url", "effort")


def _coach(spec) -> dict[str, str]:
    if not isinstance(spec, dict):
        raise ConfigError("[coach] must be a table")
    for key, value in spec.items():
        if "key" in key.lower() or "token" in key.lower() or "secret" in key.lower():
            raise ConfigError(f"[coach] {key}: API keys never go in this file. Set ZATOPEK_API_KEY "
                              "or ANTHROPIC_API_KEY in the environment instead.")
        if key not in COACH_KEYS:
            raise ConfigError(f"[coach] unknown setting {key!r}; known settings: {', '.join(COACH_KEYS)}")
        if not isinstance(value, str):
            raise ConfigError(f"[coach] {key} must be text in quotes")
    return dict(spec)


def _code(code: str, where: str) -> str:
    if code not in CODES:
        raise ConfigError(f"[{where}] unknown pace code {code!r}; known codes: {', '.join(CODES)}")
    return code


def _hr_range(code: str, value) -> tuple[int, int]:
    ok = (isinstance(value, list) and len(value) == 2
          and all(isinstance(v, int) and not isinstance(v, bool) for v in value) and 0 < value[0] < value[1])
    if not ok:
        raise ConfigError(f"[targets.hr] {code} must be [low, high] in bpm, e.g. [100, 150]")
    return value[0], value[1]


def _pace_range(code: str, value) -> tuple[int, int]:
    if not (isinstance(value, list) and len(value) == 2):
        raise ConfigError(f'[targets.pace] {code} must be [fast, slow] per km, e.g. ["4:50", "5:05"]')
    fast, slow = parse_pace(str(value[0])), parse_pace(str(value[1]))
    if fast > slow:
        raise ConfigError(f"[targets.pace] {code}: put the faster pace first")
    return fast, slow


def _marker(key: str, spec) -> Marker:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", key):
        raise ConfigError(f"[markers] {key!r}: use letters, digits, - and _ only")
    if not isinstance(spec, dict) or not spec.get("name"):
        raise ConfigError(f"[markers.{key}] needs a name")
    minutes = spec.get("minutes", 30)
    if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 1:
        raise ConfigError(f"[markers.{key}] minutes must be a whole number above 0")
    sport = spec.get("sport", "strength_training")
    if sport not in SPORTS:
        raise ConfigError(f"[markers.{key}] sport must be one of: {', '.join(SPORTS)}")
    return Marker(key=key, name=str(spec["name"]), minutes=minutes, note=str(spec.get("note", "")),
                  sport=sport, after_run=bool(spec.get("after_run", False)))


def _calendar(spec: dict) -> CalendarConfig:
    base = CalendarConfig()
    return CalendarConfig(
        name=str(spec.get("name", base.name)),
        run_weekday=_clock(spec, "run_weekday", base.run_weekday),
        run_weekend=_clock(spec, "run_weekend", base.run_weekend),
        marker_time=_clock(spec, "marker_time", base.marker_time),
        uid_suffix=str(spec.get("uid_suffix", base.uid_suffix)),
    )


def _clock(spec: dict, key: str, default: tuple[int, int]) -> tuple[int, int]:
    if key not in spec:
        return default
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(spec[key]))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ConfigError(f'[calendar] {key} must be a 24-hour time like "07:00"')
    return int(m.group(1)), int(m.group(2))
