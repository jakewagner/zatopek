import re
from pathlib import Path

import pytest

from zatopek.tarpan import Repeat, Step, TarpanError, codes_used, estimate, format_pace, parse, parse_pace

SYNTAX_DOC = Path(__file__).parent.parent / "src/zatopek/scaffold/reference/tarpan-syntax.md"


def test_distance_time_and_lap_steps():
    assert parse("8E") == [Step("distance", 8000.0, "E")]
    assert parse("0.4JG") == [Step("distance", 400.0, "JG")]
    assert parse("1.1T") == [Step("distance", 1100.0, "T")]
    assert parse("10:00T") == [Step("time", 600.0, "T")]
    assert parse("1:30:00E") == [Step("time", 5400.0, "E")]
    assert parse("0:20R") == [Step("time", 20.0, "R")]
    assert parse("0E") == [Step("lap.button", None, "E")]


def test_repeats_and_spacing():
    steps = parse("3E + 4x(1I + 0.4JG) + 2E")
    assert steps == [
        Step("distance", 3000.0, "E"),
        Repeat(4, (Step("distance", 1000.0, "I"), Step("distance", 400.0, "JG"))),
        Step("distance", 2000.0, "E"),
    ]
    assert parse("3E+4x(1I+0.4JG)+2E") == steps
    assert parse(" 3 E + 4 x ( 1 I + 0.4 JG ) + 2 E ") == steps


def test_nested_repeats():
    (outer,) = parse("2x(4x(0.4I + 1:00JG) + 3:00JG)")
    assert outer.count == 2
    inner, rest = outer.steps
    assert isinstance(inner, Repeat) and inner.count == 4
    assert rest == Step("time", 180.0, "JG")


def test_inline_pace_and_all_codes():
    assert parse("3[4:30]") == [Step("distance", 3000.0, None, 270)]
    for code in ("E", "M", "T", "I", "R", "A", "JG", "TT", "Z1", "Z5"):
        assert parse(f"1{code}")[0].code == code


def test_progression_expands_to_one_step_per_km():
    steps = parse("PROG[5; 5:30; 5:00]")
    assert [s.pace for s in steps] == [330, 322, 315, 308, 300]
    assert all(s.end == "distance" and s.value == 1000.0 for s in steps)
    assert [s.pace for s in parse("PROG[1; 5:30; 5:00]")] == [330]


@pytest.mark.parametrize("bad", [
    "", "   ", "8", "E", "8X", "8E +", "+ 8E", "8E ++ 2E", "4x(1I", "1I)", "4x()", "0x(1I)",
    "0:75R", "0:00E", "8e", "3[4:75]", "3[430]", "PROG[0; 5:30; 5:00]", "PROG[5; 5:30]", "1.2.3E", "4(1I)",
])
def test_bad_input_raises(bad):
    with pytest.raises(TarpanError):
        parse(bad)


def test_pace_helpers():
    assert parse_pace("4:30") == 270
    assert format_pace(270) == "4:30"
    assert format_pace(304.6) == "5:05"
    for bad in ("4:75", "430", "0:00", ""):
        with pytest.raises(TarpanError):
            parse_pace(bad)


def test_estimate_minutes_and_km():
    mins, km = estimate(parse("3E + 4x(1I + 0.4JG) + 2E"), {"E": 360, "I": 300, "JG": 400})
    assert km == pytest.approx(3 + 4 * 1.4 + 2)
    assert mins == pytest.approx((5 * 360 + 4 * (300 + 0.4 * 400)) / 60)
    mins, km = estimate(parse("10:00T + 0E"), {"T": 300})
    assert (mins, km) == (pytest.approx(10), pytest.approx(2))
    mins, km = estimate(parse("2[5:00]"), {})
    assert (mins, km) == (pytest.approx(10), pytest.approx(2))


def test_codes_used_keeps_first_seen_order():
    assert codes_used(parse("3E + 4x(1I + 0.4JG) + 2E + 1[4:00]")) == ["E", "I", "JG"]


def test_every_example_in_the_syntax_doc_parses():
    examples = [e for line in SYNTAX_DOC.read_text().splitlines() for e in re.findall(r"`([^`]+)`", line)]
    workouts = [e for e in examples if re.search(r"\d", e) and re.search(r"[A-Z\])]$", e)
                and "KM" not in e and "..." not in e and "–" not in e]
    assert len(workouts) >= 9
    for workout in workouts:
        assert parse(workout), workout
