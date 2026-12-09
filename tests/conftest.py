from pathlib import Path

import pytest

from zatopek import cli, config


TEST_TOML = """\
timezone = "America/Toronto"

[targets.hr]
E = [100, 150]
JG = [100, 140]
A = [100, 150]

[targets.pace]
M = ["5:35", "5:45"]
T = ["5:10", "5:25"]
I = ["4:55", "5:10"]

[markers.strength]
name = "Strength"
minutes = 40
note = "Strength session"

[markers.mobility]
name = "Mobility"
minutes = 20
after_run = true
"""


@pytest.fixture(autouse=True)
def no_update_check(monkeypatch):
    """Servers started by the tests never look up the newest version on GitHub."""
    monkeypatch.setenv("ZATOPEK_NO_UPDATE_CHECK", "1")


@pytest.fixture
def user_home(tmp_path, monkeypatch):
    """A pretend home folder, so nothing real is read or written."""
    folder = tmp_path / "userhome"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))  # what Windows uses for ~
    return folder


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """A training repo made by `zatopek init`, with fixed targets the tests can rely on."""
    monkeypatch.delenv(config.HOME_ENV, raising=False)
    assert cli.main(["init", str(tmp_path)]) == 0
    (tmp_path / "zatopek.toml").write_text(TEST_TOML)
    return tmp_path


@pytest.fixture
def cfg(home: Path) -> config.Config:
    return config.load(home)


class FakeGarmin:
    """Records calls the way the real client would receive them."""

    def __init__(self):
        self.calls = []
        self.next_id = 100
        self.fail_unschedule = False

    def _id(self):
        self.next_id += 1
        return self.next_id

    def upload_workout(self, body):
        workout_id = self._id()
        self.calls.append(("upload", workout_id, body["workoutName"]))
        return {"workoutId": workout_id}

    def schedule_workout(self, workout_id, day):
        schedule_id = self._id()
        self.calls.append(("schedule", workout_id, day))
        return {"workoutScheduleId": schedule_id}

    def unschedule_workout(self, schedule_id):
        if self.fail_unschedule:
            raise RuntimeError("404 not found")
        self.calls.append(("unschedule", schedule_id))

    def delete_workout(self, workout_id):
        self.calls.append(("delete", workout_id))

    def of(self, kind):
        return [call for call in self.calls if call[0] == kind]


@pytest.fixture
def fake():
    return FakeGarmin()
