from pathlib import Path

import pytest

from zatopek import config
from zatopek.plan import PlanError, parse_rows, read_plan


def write(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


def test_read_plan_rows_and_line_numbers(tmp_path):
    plan = write(tmp_path / "w.md", "# Week\n\nnotes | with | pipes\n\n```garmin\n"
                 "2027-03-02 | Easy + strides | 8E + 4x(0:20R + 1:40JG)\n"
                 "# a comment\n\n"
                 "2027-03-02 | Strength | @strength\n```\n\n```python\nnot | a | row\n```\n")
    rows = read_plan(plan)
    assert [(r.date, r.name, r.body, r.line) for r in rows] == [
        ("2027-03-02", "Easy + strides", "8E + 4x(0:20R + 1:40JG)", 6),
        ("2027-03-02", "Strength", "@strength", 9),
    ]
    assert rows[0].key == "2027-03-02|Easy + strides"
    assert rows[0].marker is None and rows[1].marker == "strength"


def test_two_blocks_in_one_file(tmp_path):
    plan = write(tmp_path / "w.md", "```garmin\n2027-03-02 | A | 5E\n```\ntext\n```garmin\n2027-03-03 | B | 5E\n```\n")
    assert [r.name for r in read_plan(plan)] == ["A", "B"]


@pytest.mark.parametrize("block, message", [
    ("2027-03-02 | Easy\n", "expected `date | name | workout`"),
    ("2027-03-02 |  | 8E\n", "expected `date | name | workout`"),
    ("03/02/2027 | Easy | 8E\n", "bad date"),
    ("2027-02-30 | Easy | 8E\n", "bad date"),
    ("2027-03-02 | Easy | 8E\n2027-03-02 | Easy | 5E\n", "appears twice"),
])
def test_bad_plan_lines(tmp_path, block, message):
    plan = write(tmp_path / "w.md", f"```garmin\n{block}```\n")
    with pytest.raises(PlanError, match=message):
        read_plan(plan)


def test_unclosed_block_and_missing_file(tmp_path):
    with pytest.raises(PlanError, match="never closed"):
        read_plan(write(tmp_path / "w.md", "```garmin\n2027-03-02 | Easy | 8E\n"))
    with pytest.raises(PlanError, match="Can't read"):
        read_plan(tmp_path / "nope.md")


def test_parse_rows_reports_file_and_line(tmp_path):
    plan = write(tmp_path / "w.md", "```garmin\n2027-03-02 | Easy | 8Q\n```\n")
    with pytest.raises(PlanError, match=r"w\.md:2: Can't parse step '8Q'"):
        parse_rows(read_plan(plan), ["strength"])
    plan = write(tmp_path / "w.md", "```garmin\n2027-03-02 | Gym | @gym\n```\n")
    with pytest.raises(PlanError, match=r"unknown marker @gym \(zatopek.toml has: @strength\)"):
        parse_rows(read_plan(plan), ["strength"])


def test_starter_config_is_valid_and_matches_the_example_plan(tmp_path):
    from zatopek import cli

    assert cli.main(["init", str(tmp_path)]) == 0
    starter = config.load(tmp_path)
    assert starter.hr and starter.pace and starter.markers
    assert parse_rows(read_plan(tmp_path / "plans" / "EXAMPLE_week.md"), starter.markers)


def test_config_loads(cfg, home):
    assert cfg.root == home
    assert cfg.timezone == "America/Toronto"
    assert cfg.hr["E"] == (100, 150)
    assert cfg.pace["T"] == (310, 325)
    assert cfg.markers["mobility"].after_run is True
    assert cfg.markers["strength"].minutes == 40
    assert cfg.calendar.run_weekday == (7, 0)
    assert cfg.state_path == home / "garmin" / "pushed.json"


def test_estimate_paces_prefer_explicit_then_targets_then_defaults(home):
    (home / "zatopek.toml").write_text('[targets.pace]\nT = ["4:50", "5:10"]\n[estimates]\nE = "6:00"\n')
    paces = config.load(home).estimate_paces()
    assert paces["E"] == 360 and paces["T"] == 300 and paces["JG"] == 400


def test_find_home_walks_up_and_honours_env(home, monkeypatch, tmp_path_factory):
    nested = home / "plans"
    monkeypatch.chdir(nested)
    assert config.find_home() == home.resolve()
    assert config.load().root == home.resolve()
    elsewhere = tmp_path_factory.mktemp("empty")
    monkeypatch.chdir(elsewhere)
    with pytest.raises(config.ConfigError, match="zatopek init"):
        config.find_home()
    monkeypatch.setenv(config.HOME_ENV, str(home))
    assert config.find_home() == home
    monkeypatch.setenv(config.HOME_ENV, str(elsewhere))
    with pytest.raises(config.ConfigError, match="no zatopek.toml"):
        config.find_home()


@pytest.mark.parametrize("toml, message", [
    ('timezone = "Mars/Olympus"', "unknown timezone"),
    ("[targets.hr]\nE = [150, 100]", "must be \\[low, high\\]"),
    ("[targets.hr]\nE = [100]", "must be \\[low, high\\]"),
    ("[targets.hr]\nQ = [100, 150]", "unknown pace code 'Q'"),
    ('[targets.pace]\nT = ["5:05", "4:50"]', "faster pace first"),
    ('[targets.pace]\nT = ["4:50"]', "must be \\[fast, slow\\]"),
    ('[targets.pace]\nT = ["4:75", "5:00"]', "Bad pace"),
    ('[targets.hr]\nE = [100, 150]\n[targets.pace]\nE = ["5:00", "6:00"]', "both a heart rate and a pace"),
    ("[markers.gym]\nminutes = 30", "needs a name"),
    ('[markers.gym]\nname = "Gym"\nminutes = 0', "minutes must be"),
    ('[markers.gym]\nname = "Gym"\nsport = "curling"', "sport must be one of"),
    ('[calendar]\nrun_weekday = "25:00"', "24-hour time"),
    ("custom_pace_tolerance = -1", "custom_pace_tolerance"),
    ("timezone = ", "zatopek.toml"),
])
def test_bad_config(home, toml, message):
    (home / "zatopek.toml").write_text(toml + "\n")
    with pytest.raises(config.ConfigError, match=message):
        config.load(home)
