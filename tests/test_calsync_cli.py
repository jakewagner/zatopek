import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from zatopek import calsync, cli, config
from zatopek.plan import Row

TZ = ZoneInfo("America/Toronto")
WEEK = [
    Row("2027-03-02", "Easy", "8E"),                       # Tuesday
    Row("2027-03-02", "Mobility", "@mobility"),            # after_run
    Row("2027-03-02", "Strength", "@strength"),
    Row("2027-03-03", "Strength", "@strength"),            # no run that day
    Row("2027-03-06", "Long run", "18E"),                  # Saturday
    Row("2027-03-06", "Shakeout", "3JG"),                  # second run of the day
]


def by_name(events):
    return {(ev["date"], ev["summary"]): ev for ev in events}


def test_default_times_and_durations(cfg):
    events = by_name(calsync.build_events(WEEK, cfg))
    easy = events[("2027-03-02", "Run: Easy")]
    assert easy["start"] == datetime(2027, 3, 2, 7, 0, tzinfo=TZ)
    assert easy["minutes"] == 55  # 8 km at 6:15/km = 50 min, +5 to get out the door
    assert easy["uid"] == "2027-03-02-easy@zatopek"
    assert easy["description"] == "8E\n~8.0 km, ~50 min\nTargets: E HR 100-150"

    # after_run marker starts when that day's run ends; others use marker_time
    assert events[("2027-03-02", "Mobility")]["start"] == datetime(2027, 3, 2, 7, 55, tzinfo=TZ)
    assert events[("2027-03-02", "Strength")]["start"] == datetime(2027, 3, 2, 18, 0, tzinfo=TZ)
    assert events[("2027-03-03", "Strength")]["minutes"] == 40

    assert events[("2027-03-06", "Run: Long run")]["start"] == datetime(2027, 3, 6, 10, 0, tzinfo=TZ)
    assert events[("2027-03-06", "Run: Shakeout")]["start"] == datetime(2027, 3, 6, 18, 0, tzinfo=TZ)
    starts = [ev["start"] for ev in calsync.build_events(WEEK, cfg)]
    assert starts == sorted(starts)


def test_ics_escapes_and_uses_the_configured_timezone(cfg):
    (ev,) = calsync.build_events([Row("2027-03-04", "Threshold; 2x2km, hard", "3E + 2x(2T + 2:00JG) + 2E")], cfg)
    text = calsync.ics(ev, cfg.timezone)
    assert "DTSTART;TZID=America/Toronto:20270304T070000" in text
    assert r"SUMMARY:Run: Threshold\; 2x2km\, hard" in text
    assert r"\nTargets: E HR 100-150\, T 5:10-5:25/km\, JG HR 100-140" in text
    assert text.endswith("END:VCALENDAR\r\n")


class FakeEvent:
    def __init__(self, calendar, uid, start, summary="old"):
        self.calendar, self.uid, self.start, self.summary = calendar, uid, start, summary
        self.saved = False

    def get_icalendar_component(self):
        event = self

        class Component(dict):
            def decoded(self, key):
                return event.start

        return Component(UID=self.uid)

    def edit_icalendar_component(self):
        event = self

        class Edit:
            def __enter__(self):
                self.fields = {}
                return self.fields

            def __exit__(self, *exc):
                event.summary = self.fields["SUMMARY"]

        return Edit()

    def save(self):
        self.saved = True

    def delete(self):
        self.calendar.objects.remove(self)


class FakeCalendar:
    def __init__(self):
        self.objects, self.added = [], []

    def search(self, **kwargs):
        return list(self.objects)

    def add_event(self, text):
        self.added.append(text)


def test_sync_creates_updates_moves_and_deletes(cfg):
    cal = FakeCalendar()
    moved_by_athlete = FakeEvent(cal, "2027-03-02-easy@zatopek", datetime(2027, 3, 2, 12, 30, tzinfo=TZ))
    plan_changed_day = FakeEvent(cal, "2027-03-06-long-run@zatopek", datetime(2027, 3, 7, 10, 0, tzinfo=TZ))
    dropped = FakeEvent(cal, "2027-03-05-tempo@zatopek", datetime(2027, 3, 5, 7, 0, tzinfo=TZ))
    not_ours = FakeEvent(cal, "dentist@example.com", datetime(2027, 3, 3, 9, 0, tzinfo=TZ))
    cal.objects += [moved_by_athlete, plan_changed_day, dropped, not_ours]

    events = calsync.build_events(WEEK, cfg)
    counts = calsync.sync(events, cfg, cal)

    assert counts == {"created": 4, "updated": 1, "moved": 1, "deleted": 1}
    assert moved_by_athlete.saved and moved_by_athlete.summary == "Run: Easy"
    assert moved_by_athlete.start.hour == 12  # the athlete's time is left alone
    assert cal.objects == [moved_by_athlete, not_ours]
    assert len(cal.added) == 5
    assert calsync.sync([], cfg, cal) == {"created": 0, "updated": 0, "moved": 0, "deleted": 0}


def test_credentials_from_env_or_file(monkeypatch, tmp_path):
    for key in ("URL", "USERNAME", "PASSWORD"):
        monkeypatch.delenv(f"CALDAV_{key}", raising=False)
    monkeypatch.setattr(calsync, "CREDENTIALS_FILE", str(tmp_path / "caldav.json"))
    with pytest.raises(calsync.CalendarError, match="No calendar login found"):
        calsync.credentials()
    (tmp_path / "caldav.json").write_text(json.dumps({"url": "https://dav.example", "username": "me"}))
    with pytest.raises(calsync.CalendarError, match="missing: password"):
        calsync.credentials()
    monkeypatch.setenv("CALDAV_URL", "https://dav.example")
    monkeypatch.setenv("CALDAV_USERNAME", "me")
    monkeypatch.setenv("CALDAV_PASSWORD", "secret")
    assert calsync.credentials() == {"url": "https://dav.example", "username": "me", "password": "secret"}


# ---------- command line ----------
def test_init_creates_a_working_repo_and_never_overwrites(home, capsys):
    for name in ("AGENTS.md", "CLAUDE.md", "zatopek.toml", ".gitignore", "plans/EXAMPLE_week.md",
                 "reference/tarpan-syntax.md", "reference/weekly-review.md", "reference/garmin-setup.md"):
        assert (home / name).is_file(), name
    assert not (home / "gitignore").exists()
    (home / "CLAUDE.md").write_text("mine")
    capsys.readouterr()
    assert cli.main(["init", str(home)]) == 0
    assert (home / "CLAUDE.md").read_text() == "mine"
    assert "0 file(s) created" in capsys.readouterr().out


def test_check_and_dry_run_push_on_the_example_plan(home, capsys, monkeypatch):
    monkeypatch.setattr("zatopek.garmin.connect", lambda: pytest.fail("a dry run must not log in"))
    plan = str(home / "plans" / "EXAMPLE_week.md")
    assert cli.main(["--home", str(home), "check", plan]) == 0
    out = capsys.readouterr().out
    assert "2027-03-04  Threshold 2x2km  [3E + 2x(2T + 2:00JG) + 2E]" in out
    assert "40 min marker: Strength" in out
    assert cli.main(["--home", str(home), "push", plan]) == 0
    assert "Dry run. Add --push to upload." in capsys.readouterr().out
    assert not (home / "garmin").exists()


def test_push_with_flag_uploads_through_the_client(home, capsys, monkeypatch, fake):
    monkeypatch.setattr("zatopek.garmin.connect", lambda: fake)
    plan = str(home / "plans" / "EXAMPLE_week.md")
    assert cli.main(["--home", str(home), "push", plan, "--push"]) == 0
    assert len(fake.of("schedule")) == 6
    assert len(json.loads((home / "garmin" / "pushed.json").read_text())) == 7  # 6 sessions + marker cache


def test_calendar_dry_run_lists_events(home, capsys, monkeypatch):
    monkeypatch.setattr("zatopek.calsync.open_calendar", lambda cfg: pytest.fail("a dry run must not connect"))
    assert cli.main(["--home", str(home), "calendar", str(home / "plans" / "EXAMPLE_week.md")]) == 0
    out = capsys.readouterr().out
    assert "Tue 2027-03-02 07:00" in out and "Dry run." in out


def test_errors_exit_2_with_a_clear_message(home, capsys, monkeypatch, tmp_path_factory):
    bad = home / "plans" / "bad.md"
    bad.write_text("```garmin\n2027-03-02 | Easy | 8Q\n```\n")
    assert cli.main(["--home", str(home), "check", str(bad)]) == 2
    assert "bad.md:2: Can't parse step '8Q'" in capsys.readouterr().err
    empty = home / "plans" / "empty.md"
    empty.write_text("# nothing scheduled\n")
    assert cli.main(["--home", str(home), "push", str(empty)]) == 2
    assert "no ```garmin block" in capsys.readouterr().err
    monkeypatch.delenv(config.HOME_ENV, raising=False)
    monkeypatch.chdir(tmp_path_factory.mktemp("nowhere"))
    assert cli.main(["check", str(bad)]) == 2
    assert "zatopek init" in capsys.readouterr().err


def test_workouts_delete_needs_yes(home, capsys, monkeypatch):
    monkeypatch.setattr("zatopek.garmin.connect", lambda: pytest.fail("must not log in without --yes"))
    assert cli.main(["--home", str(home), "workouts", "delete", "123"]) == 1
    assert "Refusing without --yes" in capsys.readouterr().out
