"""Sync week plans to a personal CalDAV calendar as timed events you can move.

Rules
- One event per plan row. The UID is stable (date + name), so re-runs update, never duplicate.
- New events get default times from ``[calendar]`` in zatopek.toml. If an event already exists
  on its planned date, its time is left alone (you moved it, it stays) and only the title and
  description are refreshed.
- If the plan moves a session to another day, the event moves to that day at the default time.
- Events this tool created that are no longer in the given plans (same date range) are deleted.

Credentials come from ``CALDAV_URL``, ``CALDAV_USERNAME`` and ``CALDAV_PASSWORD``, or from
``~/.config/zatopek/caldav.json`` with ``url``, ``username`` and ``password`` keys.
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Config
from .plan import Row, parse_rows
from .tarpan import codes_used, estimate, format_pace

CREDENTIALS_FILE = "~/.config/zatopek/caldav.json"


class CalendarError(RuntimeError):
    pass


def credentials() -> dict:
    env = {key: os.environ.get(f"CALDAV_{key.upper()}") for key in ("url", "username", "password")}
    if all(env.values()):
        return env
    path = Path(CREDENTIALS_FILE).expanduser()
    if not path.is_file():
        raise CalendarError(
            f"No calendar login found. Set CALDAV_URL, CALDAV_USERNAME and CALDAV_PASSWORD, "
            f"or create {CREDENTIALS_FILE} with url, username and password keys.")
    data = json.loads(path.read_text(encoding="utf-8"))
    missing = [key for key in env if not data.get(key)]
    if missing:
        raise CalendarError(f"{path} is missing: {', '.join(missing)}")
    return {key: data[key] for key in env}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _targets_line(nodes, cfg: Config) -> str:
    notes = []
    for code in codes_used(nodes):
        if code in cfg.hr:
            notes.append(f"{code} HR {cfg.hr[code][0]}-{cfg.hr[code][1]}")
        elif code in cfg.pace:
            notes.append(f"{code} {format_pace(cfg.pace[code][0])}-{format_pace(cfg.pace[code][1])}/km")
    return "Targets: " + ", ".join(notes) if notes else ""


def build_events(rows: list[Row], cfg: Config) -> list[dict]:
    """Plan rows -> event dicts with default start times."""
    parsed = parse_rows(rows, cfg.markers)
    tz = ZoneInfo(cfg.timezone)
    cal = cfg.calendar
    paces = cfg.estimate_paces()
    events, run_end = [], {}

    def at(day: date, clock: tuple[int, int]) -> datetime:
        return datetime(day.year, day.month, day.day, *clock, tzinfo=tz)

    for row in rows:  # runs first, so "after_run" markers can follow them
        if row.marker is not None:
            continue
        day = date.fromisoformat(row.date)
        mins, km = estimate(parsed[row.key], paces)
        minutes = int(math.ceil((mins + 5) / 5) * 5)  # +5 min to get out the door
        if row.date in run_end:  # second run of the day goes to the later slot
            start = max(at(day, cal.marker_time), run_end[row.date])
        else:
            start = at(day, cal.run_weekend if day.weekday() >= 5 else cal.run_weekday)
        run_end[row.date] = start + timedelta(minutes=minutes)
        lines = [row.body, f"~{km:.1f} km, ~{int(mins)} min", _targets_line(parsed[row.key], cfg)]
        events.append({"date": row.date, "uid": f"{row.date}-{_slug(row.name)}{cal.uid_suffix}",
                       "summary": f"Run: {row.name}", "start": start, "minutes": minutes,
                       "description": "\n".join(line for line in lines if line)})

    for row in rows:
        if row.marker is None:
            continue
        marker = cfg.markers[row.marker]
        day = date.fromisoformat(row.date)
        start = run_end[row.date] if marker.after_run and row.date in run_end else at(day, cal.marker_time)
        events.append({"date": row.date, "uid": f"{row.date}-{_slug(row.name)}{cal.uid_suffix}",
                       "summary": row.name, "start": start, "minutes": marker.minutes,
                       "description": marker.note or marker.name})
    return sorted(events, key=lambda ev: ev["start"])


def ics(ev: dict, timezone: str) -> str:
    fmt = "%Y%m%dT%H%M%S"
    end = ev["start"] + timedelta(minutes=ev["minutes"])

    def esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")

    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//zatopek//EN",
        "BEGIN:VEVENT",
        f"UID:{ev['uid']}",
        f"DTSTAMP:{datetime.now(ZoneInfo('UTC')).strftime(fmt)}Z",
        f"DTSTART;TZID={timezone}:{ev['start'].strftime(fmt)}",
        f"DTEND;TZID={timezone}:{end.strftime(fmt)}",
        f"SUMMARY:{esc(ev['summary'])}",
        f"DESCRIPTION:{esc(ev['description'])}",
        "END:VEVENT", "END:VCALENDAR", ""])


def open_calendar(cfg: Config):
    import caldav

    login = credentials()
    client = caldav.DAVClient(url=login["url"], username=login["username"], password=login["password"])
    calendars = client.principal().calendars()
    wanted = cfg.calendar.name.strip().lower()
    for cal in calendars:
        if (cal.name or "").strip().lower() == wanted:
            return cal
    raise CalendarError(f"No calendar named {cfg.calendar.name!r}. Found: {[c.name for c in calendars]}")


def sync(events: list[dict], cfg: Config, calendar) -> dict:
    """Write events to the calendar. Returns counts of created/updated/moved/deleted."""
    counts = {"created": 0, "updated": 0, "moved": 0, "deleted": 0}
    if not events:
        return counts
    tz = ZoneInfo(cfg.timezone)
    suffix = cfg.calendar.uid_suffix
    first = min(date.fromisoformat(ev["date"]) for ev in events)
    last = max(date.fromisoformat(ev["date"]) for ev in events) + timedelta(days=1)

    existing = {}
    for obj in calendar.search(start=datetime(first.year, first.month, first.day, tzinfo=tz),
                               end=datetime(last.year, last.month, last.day, tzinfo=tz),
                               event=True, expand=False):
        uid = str(obj.get_icalendar_component().get("UID", ""))
        if uid.endswith(suffix):
            existing[uid] = obj

    for ev in events:
        obj = existing.pop(ev["uid"], None)
        if obj is None:
            calendar.add_event(ics(ev, cfg.timezone))
            counts["created"] += 1
            continue
        current = obj.get_icalendar_component().decoded("DTSTART")
        if hasattr(current, "date") and current.date() == date.fromisoformat(ev["date"]):
            with obj.edit_icalendar_component() as comp:
                comp["SUMMARY"] = ev["summary"]
                comp["DESCRIPTION"] = ev["description"]
            obj.save()
            counts["updated"] += 1
        else:  # the plan moved it to another day: reset to the default time there
            obj.delete()
            calendar.add_event(ics(ev, cfg.timezone))
            counts["moved"] += 1
    for obj in existing.values():  # ours, in range, no longer planned
        obj.delete()
        counts["deleted"] += 1
    return counts
