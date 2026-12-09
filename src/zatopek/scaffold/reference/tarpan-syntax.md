# Tarpan workout syntax

The syntax comes from [Tarpan](https://tarpan.app/), a workout builder for runners. Zatopek
reads the subset described here with its own parser; power zones (`P1`–`P5`) are not supported.
Zatopek is not affiliated with Tarpan.

One line describes one run. Steps are joined with `+`. Repeats are written `Nx(...)` and can be nested.
Spaces are ignored. Distances are in kilometres.

**Example:** `2.5E + 3x(0.8I + 0.4JG) + 2.5E`

## A step is a duration followed by a pace

**Durations**

| Written | Meaning |
|---|---|
| `5`, `0.4` | Distance in km |
| `10:00`, `1:30:00` | Time (`M:SS` or `H:MM:SS`) |
| `0` | Open step, ends when you press lap |

**Pace codes**

| Code | Meaning |
|---|---|
| E | Easy |
| M | Marathon |
| T | Threshold |
| I | Interval (about 5K pace) |
| R | Repetition (about mile pace), also strides |
| A | Active |
| JG | Jog / recovery |
| TT | Time trial |
| Z1–Z5 | Heart rate zones |

What each code means on the watch (a heart rate range, a pace range, or no alert) is set per
athlete in `zatopek.toml`. A code with no target there gets no alert.

**Inline pace:** `[M:SS]` per km in place of a code, e.g. `3[4:30]` is 3 km at 4:30/km.
The watch target is that pace plus or minus 5 seconds.

**Progression:** `PROG[KM; FROM; TO]` with a whole number of km, e.g. `PROG[5; 5:30; 5:00]`.
It becomes one step per km, with the pace moving evenly from the first to the last.

## How steps appear on the watch
- An `E` or `JG` step at the very start is the warm-up, and at the very end the cool-down.
- A `JG` step inside a repeat is a recovery. Recoveries never carry an alert, because heart
  rate lags after a hard rep.
- Everything else is an interval step.

## More examples

| Workout | Tarpan |
|---|---|
| 10 km easy | `10E` |
| Easy with strides | `8E + 4x(0:20R + 1:40JG)` |
| 4 x 1 km intervals | `3E + 4x(1I + 0.4JG) + 2E` |
| Threshold with timed recovery | `3E + 2x(3T + 2:00JG) + 2E` |
| Long run, last 5 km quicker | `20E + PROG[5; 5:30; 5:10]` |
| Sets of repeats | `3E + 2x(4x(0.4I + 1:00JG) + 3:00JG) + 2E` |
