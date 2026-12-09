"""Build Garmin workouts from plan rows and keep the Garmin calendar in step with the plan.

Uploading and scheduling use the unofficial ``garminconnect`` library, because Garmin's
official Personal API is read-only. Anything that talks to Garmin takes a ``client`` so it
can be tested without a network.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from .config import SPORTS, Config, Marker
from .plan import Row, parse_rows
from .tarpan import Node, Repeat, Step, format_pace, parse

TOKENS_ENV = "GARMINTOKENS"  # a token folder, or the token JSON itself (for servers)
DEFAULT_TOKENS = "~/.garminconnect"
TEMPLATES_KEY = "_templates"
EASY_CODES = ("E", "JG")

RUNNING = {"sportTypeId": 1, "sportTypeKey": "running"}
STEP_TYPE = {"warmup": 1, "cooldown": 2, "interval": 3, "recovery": 4, "repeat": 6}
END = {"lap.button": 1, "time": 2, "distance": 3, "iterations": 7}
NO_TARGET = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
HR_TARGET = {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone", "displayOrder": 4}
PACE_TARGET = {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6}


# ---------- workout JSON ----------
def alert(step: Step, cfg: Config) -> tuple[str, float, float] | None:
    """The alert a step gets on the watch: ("pace", fast, slow) in seconds per km,
    ("heart_rate", low, high) in bpm, or None for no alert."""
    if step.pace:
        return "pace", max(1, step.pace - cfg.custom_pace_tolerance), step.pace + cfg.custom_pace_tolerance
    if step.code in cfg.pace:
        fast, slow = cfg.pace[step.code]
        return "pace", fast, slow
    if step.code in cfg.hr:
        low, high = cfg.hr[step.code]
        return "heart_rate", low, high
    return None


def target(step: Step, cfg: Config) -> tuple[dict, float | None, float | None]:
    """(target type, value one, value two) for a step. Pace values are m/s, slower first."""
    found = alert(step, cfg)
    if found is None:
        return dict(NO_TARGET), None, None
    kind, first, second = found
    if kind == "heart_rate":
        return dict(HR_TARGET), first, second
    return dict(PACE_TARGET), round(1000 / second, 6), round(1000 / first, 6)


def step_kind(step: Step, index: int, total: int, top: bool) -> str:
    if top and total > 1 and step.code in EASY_CODES:
        if index == 0:
            return "warmup"
        if index == total - 1:
            return "cooldown"
    if not top and step.code == "JG":
        return "recovery"
    return "interval"


def build_steps(nodes, cfg: Config, counter: list[int], top: bool = False) -> list[dict]:
    out = []
    for i, node in enumerate(nodes):
        counter[0] += 1
        order = counter[0]
        if isinstance(node, Repeat):
            out.append({
                "type": "RepeatGroupDTO", "stepOrder": order,
                "stepType": {"stepTypeId": STEP_TYPE["repeat"], "stepTypeKey": "repeat"},
                "numberOfIterations": node.count, "smartRepeat": False,
                "endCondition": {"conditionTypeId": END["iterations"], "conditionTypeKey": "iterations"},
                "endConditionValue": float(node.count),
                "workoutSteps": build_steps(node.steps, cfg, counter),
            })
            continue
        kind = step_kind(node, i, len(nodes), top)
        # Heart rate lags after a hard rep, so recoveries inside repeats carry no alerts.
        tt, v1, v2 = (dict(NO_TARGET), None, None) if kind == "recovery" else target(node, cfg)
        out.append({
            "type": "ExecutableStepDTO", "stepOrder": order,
            "stepType": {"stepTypeId": STEP_TYPE[kind], "stepTypeKey": kind},
            "endCondition": {"conditionTypeId": END[node.end], "conditionTypeKey": node.end},
            "endConditionValue": node.value,
            "targetType": tt, "targetValueOne": v1, "targetValueTwo": v2,
        })
    return out


def workout_json(name: str, tarpan: str, cfg: Config) -> dict:
    return {
        "workoutName": name,
        "description": tarpan,
        "sportType": RUNNING,
        "workoutSegments": [{
            "segmentOrder": 1, "sportType": RUNNING,
            "workoutSteps": build_steps(parse(tarpan), cfg, [0], top=True),
        }],
    }


def marker_json(marker: Marker) -> dict:
    """A one-step timer workout, so the session shows on the Garmin calendar and watch."""
    sport = {"sportTypeId": SPORTS[marker.sport], "sportTypeKey": marker.sport}
    return {
        "workoutName": marker.name, "description": marker.note, "sportType": sport,
        "workoutSegments": [{"segmentOrder": 1, "sportType": sport, "workoutSteps": [{
            "type": "ExecutableStepDTO", "stepOrder": 1,
            "stepType": {"stepTypeId": STEP_TYPE["interval"], "stepTypeKey": "interval"},
            "endCondition": {"conditionTypeId": END["time"], "conditionTypeKey": "time"},
            "endConditionValue": float(marker.minutes * 60),
            "targetType": dict(NO_TARGET)}]}],
    }


def describe(nodes: list[Node] | tuple[Node, ...], cfg: Config, indent: str = "  ", top: bool = True) -> list[str]:
    """Human-readable lines for a dry run, showing the alert each step gets on the watch."""
    lines = []
    for i, node in enumerate(nodes):
        if isinstance(node, Repeat):
            lines.append(f"{indent}repeat x{node.count}")
            lines += describe(node.steps, cfg, indent + "  ", top=False)
            continue
        if node.end == "distance":
            amount = f"{node.value / 1000:g} km"
        elif node.end == "time":
            amount = f"{int(node.value)} s"
        else:
            amount = "lap"
        recovery = step_kind(node, i, len(nodes), top) == "recovery"
        tt, v1, v2 = (NO_TARGET, None, None) if recovery else target(node, cfg)
        text = "no.target (recovery)" if recovery else tt["workoutTargetTypeKey"]
        if text == "pace.zone":
            text += f" {format_pace(1000 / v2)}-{format_pace(1000 / v1)}/km"
        elif text == "heart.rate.zone":
            text += f" {v1}-{v2} bpm"
        label = node.code or f"[{format_pace(node.pace)}]"
        lines.append(f"{indent}{amount:>8}  {label:6} {text}")
    return lines


# ---------- pushing a plan ----------
def _load_state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _remove(client, prev: dict, out) -> None:
    """Take a previously pushed session off the calendar, and delete its workout if we made it."""
    if prev.get("scheduleId"):
        try:
            client.unschedule_workout(prev["scheduleId"])
        except Exception as e:  # already gone on Garmin's side is fine
            out(f"  warn: unschedule {prev['scheduleId']}: {e}")
    if prev.get("created"):
        try:
            client.delete_workout(prev["workoutId"])
        except Exception as e:
            out(f"  warn: delete {prev['workoutId']}: {e}")


def _marker_id(client, state: dict, marker: Marker) -> int:
    cache = state.setdefault(TEMPLATES_KEY, {})
    if marker.key not in cache:
        cache[marker.key] = client.upload_workout(marker_json(marker))["workoutId"]
    return cache[marker.key]


def push(rows: list[Row], cfg: Config, client, out=print) -> None:
    """Upload and schedule every row of one plan.

    Re-pushing replaces what was pushed before for the same date and name, and removes
    sessions inside the plan's date range that the plan no longer has. Nothing that this
    tool didn't push is touched. State lives in ``garmin/pushed.json``.
    """
    if not rows:
        return
    parse_rows(rows, cfg.markers)  # fail on any bad line before touching Garmin
    state = _load_state(cfg.state_path)

    planned = {row.key for row in rows}
    first, last = min(row.date for row in rows), max(row.date for row in rows)
    stale = [key for key in state
             if key != TEMPLATES_KEY and first <= key.split("|")[0] <= last and key not in planned]
    for key in stale:
        _remove(client, state.pop(key), out)
        out(f"removed {key}")
    if stale:
        _save_state(cfg.state_path, state)

    for row in rows:
        prev = state.pop(row.key, None)
        if prev:
            _remove(client, prev, out)
        if row.marker is not None:
            workout_id, created = _marker_id(client, state, cfg.markers[row.marker]), False
        else:
            workout_id, created = client.upload_workout(workout_json(row.name, row.body, cfg))["workoutId"], True
        sched = client.schedule_workout(workout_id, row.date) or {}
        schedule_id = sched.get("workoutScheduleId") or sched.get("scheduleId") or sched.get("id")
        state[row.key] = {"workoutId": workout_id, "scheduleId": schedule_id, "created": created}
        _save_state(cfg.state_path, state)
        out(f"pushed {row.date} {row.name} -> workout {workout_id}, schedule {schedule_id}")


# ---------- Garmin account ----------
def token_store() -> str:
    return os.environ.get(TOKENS_ENV) or DEFAULT_TOKENS


def connect():
    """A logged-in client from saved tokens. Run `zatopek login` once first."""
    from garminconnect import Garmin

    client = Garmin()
    client.login(token_store())
    return client


def login() -> str:
    """Interactive first login (password and MFA code). Saves tokens outside the repo."""
    from getpass import getpass

    from garminconnect import Garmin

    store = token_store()
    if store.lstrip().startswith("{"):
        raise RuntimeError(f"${TOKENS_ENV} holds token JSON, not a folder. Unset it to log in again.")
    email = input("Garmin email: ").strip()
    password = getpass("Garmin password: ")
    client = Garmin(email, password, prompt_mfa=lambda: input("MFA code: ").strip())
    client.login(store)
    return f"Logged in as {client.get_full_name()}. Tokens saved to {store}"


def scheduled(client, start: date, months: int):
    """Scheduled workouts on the Garmin calendar from ``start`` forward, oldest first."""
    found = {}
    year, month = start.year, start.month
    for _ in range(months):
        data = client.get_scheduled_workouts(year, month) or {}
        for item in data.get("calendarItems") or []:
            if item.get("itemType") == "workout" and item.get("date", "") >= start.isoformat():
                found[item["id"]] = item
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return sorted(found.values(), key=lambda item: item["date"])


def all_workouts(client) -> list[dict]:
    out, start = [], 0
    while True:
        page = client.get_workouts(start, 100) or []
        out += page
        if len(page) < 100:
            return out
        start += 100
