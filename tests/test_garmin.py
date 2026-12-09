import json

import pytest

from zatopek import garmin
from zatopek.plan import PlanError, Row
from zatopek.tarpan import parse


def steps_of(tarpan, cfg):
    return garmin.workout_json("W", tarpan, cfg)["workoutSegments"][0]["workoutSteps"]


def kinds(steps):
    return [s["stepType"]["stepTypeKey"] for s in steps]


def test_warmup_intervals_recovery_cooldown(cfg):
    steps = steps_of("3E + 4x(1I + 0.4JG) + 2E", cfg)
    assert kinds(steps) == ["warmup", "repeat", "cooldown"]
    repeat = steps[1]
    assert repeat["numberOfIterations"] == 4 and repeat["endConditionValue"] == 4.0
    assert kinds(repeat["workoutSteps"]) == ["interval", "recovery"]
    assert [s["stepOrder"] for s in steps] == [1, 2, 5]
    assert [s["stepOrder"] for s in repeat["workoutSteps"]] == [3, 4]


def test_targets_heart_rate_pace_and_none(cfg):
    warmup, repeat, _ = steps_of("3E + 4x(1I + 0.4JG) + 2E", cfg)
    assert warmup["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone"
    assert (warmup["targetValueOne"], warmup["targetValueTwo"]) == (100, 150)
    assert warmup["endCondition"]["conditionTypeKey"] == "distance" and warmup["endConditionValue"] == 3000.0

    interval, recovery = repeat["workoutSteps"]
    assert interval["targetType"]["workoutTargetTypeKey"] == "pace.zone"
    # I is 4:55-5:10/km -> m/s, slower value first
    assert interval["targetValueOne"] == pytest.approx(1000 / 310, abs=1e-6)
    assert interval["targetValueTwo"] == pytest.approx(1000 / 295, abs=1e-6)
    # recoveries inside repeats never alert, even though JG has a heart rate target
    assert recovery["targetType"]["workoutTargetTypeKey"] == "no.target"
    assert recovery["targetValueOne"] is None


def test_single_step_run_is_an_interval_with_its_target(cfg):
    (only,) = steps_of("10E", cfg)
    assert kinds([only]) == ["interval"]
    assert only["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone"


def test_strides_inline_pace_time_and_lap(cfg):
    _, repeat = steps_of("8E + 4x(0:20R + 1:40JG)", cfg)
    stride = repeat["workoutSteps"][0]
    assert stride["targetType"]["workoutTargetTypeKey"] == "no.target"
    assert stride["endCondition"]["conditionTypeKey"] == "time" and stride["endConditionValue"] == 20.0

    (custom,) = steps_of("3[4:30]", cfg)
    assert custom["targetValueOne"] == pytest.approx(1000 / 275, abs=1e-6)
    assert custom["targetValueTwo"] == pytest.approx(1000 / 265, abs=1e-6)

    lap = steps_of("2E + 0E + 2E", cfg)[1]
    assert lap["endCondition"]["conditionTypeKey"] == "lap.button" and lap["endConditionValue"] is None


def test_describe_lines(cfg):
    lines = garmin.describe(parse("3E + 2x(2T + 2:00JG) + 1[4:30]"), cfg)
    assert lines == [
        "      3 km  E      heart.rate.zone 100-150 bpm",
        "  repeat x2",
        "        2 km  T      pace.zone 5:10-5:25/km",
        "       120 s  JG     no.target (recovery)",
        "      1 km  [4:30] pace.zone 4:25-4:35/km",
    ]


def test_marker_json(cfg):
    body = garmin.marker_json(cfg.markers["strength"])
    assert body["workoutName"] == "Strength"
    assert body["sportType"] == {"sportTypeId": 5, "sportTypeKey": "strength_training"}
    assert body["workoutSegments"][0]["workoutSteps"][0]["endConditionValue"] == 2400.0


WEEK = [
    Row("2027-03-02", "Easy", "8E"),
    Row("2027-03-02", "Strength", "@strength"),
    Row("2027-03-04", "Threshold", "3E + 2x(2T + 2:00JG) + 2E"),
    Row("2027-03-05", "Strength", "@strength"),
]


def state_of(cfg):
    return json.loads(cfg.state_path.read_text())


def test_push_uploads_schedules_and_records_state(cfg, fake):
    out = []
    garmin.push(WEEK, cfg, fake, out.append)
    # two runs plus one shared marker workout, four calendar entries
    assert len(fake.of("upload")) == 3 and len(fake.of("schedule")) == 4
    state = state_of(cfg)
    assert set(state) == {"_templates", *(row.key for row in WEEK)}
    assert state["2027-03-02|Easy"]["created"] is True
    assert state["2027-03-02|Strength"]["created"] is False
    assert state["2027-03-02|Strength"]["workoutId"] == state["2027-03-05|Strength"]["workoutId"]
    assert state["_templates"] == {"strength": state["2027-03-02|Strength"]["workoutId"]}
    assert len(out) == 4 and all(line.startswith("pushed ") for line in out)


def test_repush_replaces_runs_and_keeps_the_marker_workout(cfg, fake):
    garmin.push(WEEK, cfg, fake, lambda _: None)
    before = state_of(cfg)
    fake.calls.clear()
    garmin.push(WEEK, cfg, fake, lambda _: None)
    after = state_of(cfg)

    assert len(fake.of("unschedule")) == 4
    # only the run workouts we created are deleted; the shared marker workout survives
    assert {call[1] for call in fake.of("delete")} == {
        before["2027-03-02|Easy"]["workoutId"], before["2027-03-04|Threshold"]["workoutId"]}
    assert [call[2] for call in fake.of("upload")] == ["Easy", "Threshold"]
    assert after["_templates"] == before["_templates"]
    assert after["2027-03-02|Easy"]["workoutId"] != before["2027-03-02|Easy"]["workoutId"]


def test_repush_prunes_sessions_dropped_from_the_plan_but_only_in_range(cfg, fake):
    garmin.push(WEEK, cfg, fake, lambda _: None)
    garmin.push([Row("2027-03-09", "Next week", "5E")], cfg, fake, lambda _: None)
    before = state_of(cfg)
    fake.calls.clear()
    out = []
    garmin.push([WEEK[0], WEEK[3]], cfg, fake, out.append)  # Mar 2 strength and Mar 4 threshold dropped
    state = state_of(cfg)

    assert "removed 2027-03-02|Strength" in out and "removed 2027-03-04|Threshold" in out
    assert "2027-03-04|Threshold" not in state and "2027-03-02|Strength" not in state
    assert state["2027-03-09|Next week"] == before["2027-03-09|Next week"]  # outside the date range
    assert ("delete", before["2027-03-04|Threshold"]["workoutId"]) in fake.calls
    assert ("delete", before["_templates"]["strength"]) not in fake.calls


def test_push_survives_sessions_already_gone_from_garmin(cfg, fake):
    garmin.push(WEEK[:1], cfg, fake, lambda _: None)
    fake.fail_unschedule = True
    out = []
    garmin.push(WEEK[:1], cfg, fake, out.append)
    assert any(line.startswith("  warn: unschedule") for line in out)
    assert out[-1].startswith("pushed 2027-03-02 Easy")


def test_push_validates_everything_before_touching_garmin(cfg, fake):
    rows = [WEEK[0], Row("2027-03-03", "Broken", "8Q", "w.md", 7)]
    with pytest.raises(PlanError, match="w.md:7"):
        garmin.push(rows, cfg, fake, lambda _: None)
    with pytest.raises(PlanError, match="unknown marker @gym"):
        garmin.push([WEEK[0], Row("2027-03-03", "Gym", "@gym")], cfg, fake, lambda _: None)
    assert fake.calls == [] and not cfg.state_path.exists()


def test_scheduled_filters_dedupes_and_sorts():
    class Client:
        def __init__(self):
            self.asked = []

        def get_scheduled_workouts(self, year, month):
            self.asked.append((year, month))
            if (year, month) == (2026, 12):
                return {"calendarItems": [
                    {"id": 2, "itemType": "workout", "date": "2026-12-20", "title": "B"},
                    {"id": 1, "itemType": "workout", "date": "2026-12-01", "title": "old"},
                    {"id": 9, "itemType": "activity", "date": "2026-12-21"}]}
            if (year, month) == (2027, 1):
                return {"calendarItems": [
                    {"id": 2, "itemType": "workout", "date": "2026-12-20", "title": "B"},
                    {"id": 3, "itemType": "workout", "date": "2027-01-02", "title": "C"}]}
            return None

    from datetime import date
    client = Client()
    items = garmin.scheduled(client, date(2026, 12, 8), 3)
    assert client.asked == [(2026, 12), (2027, 1), (2027, 2)]
    assert [item["id"] for item in items] == [2, 3]


def test_all_workouts_pages_through_the_library():
    class Client:
        def get_workouts(self, start, limit):
            total = 230
            return [{"workoutId": i} for i in range(start, min(start + limit, total))]

    assert len(garmin.all_workouts(Client())) == 230


def test_token_store_env(monkeypatch):
    monkeypatch.delenv(garmin.TOKENS_ENV, raising=False)
    assert garmin.token_store() == "~/.garminconnect"
    monkeypatch.setenv(garmin.TOKENS_ENV, "/data/tokens")
    assert garmin.token_store() == "/data/tokens"
