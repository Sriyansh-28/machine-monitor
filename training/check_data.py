"""Check MetroPT-3 against what its page says about it, and write the findings down.

    uv run python -m training.check_data

Writes docs/data-report.md, its two charts, and results/data_check.json.
"""

import json
from pathlib import Path
from typing import Any

import matplotlib as mpl
import numpy as np
from matplotlib import dates as mdates
from matplotlib import pyplot as plt

from machine_monitor.signals import DIGITAL, SECONDS_PER_READING, SIGNALS
from training.dataset import Readings, load, to_seconds
from training.failures import FAILURES

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "docs" / "data-report.md"
RESULTS = ROOT / "results" / "data_check.json"
CHARTS = ROOT / "docs" / "img"

HOUR, DAY = 3600, 86_400
GAP = 60  # seconds without a reading that count as a gap
LONG_RUN_HOURS = 4

INK, MUTED, GRID, BLUE, BAND = "#191919", "#666666", "#e4e4e4", "#257de0", "#dcdcdc"


def moment(second: int) -> str:
    return str(np.datetime64(int(second), "s").astype("datetime64[m]")).replace("T", " ")


def runs(active: np.ndarray, seconds: np.ndarray, max_gap: int = GAP) -> np.ndarray:
    """First and last index of every unbroken stretch where active is true. A gap breaks it."""
    if not len(active):
        return np.empty((0, 2), dtype=np.int64)
    breaks = (np.diff(seconds) > max_gap) | (np.diff(active.astype(np.int8)) != 0)
    starts = np.concatenate([[0], np.flatnonzero(breaks) + 1])
    ends = np.concatenate([starts[1:] - 1, [len(active) - 1]])
    return np.column_stack([starts, ends])[active[starts]]


def check_sampling(data: Readings) -> dict[str, Any]:
    steps = np.diff(data.seconds)
    gaps = steps > GAP
    longest = int(np.argmax(steps))
    span = int(data.seconds[-1] - data.seconds[0]) + SECONDS_PER_READING
    return {
        "rows": len(data),
        "first": moment(data.seconds[0]),
        "last": moment(data.seconds[-1]),
        "median_step_seconds": float(np.median(steps)),
        "percent_of_steps_9_to_13_seconds": round(
            100 * float(np.mean((steps >= 9) & (steps <= 13))), 2
        ),
        "duplicate_times": int(np.sum(steps == 0)),
        "out_of_order": int(np.sum(steps < 0)),
        "percent_of_time_covered": round(100 * len(data) * SECONDS_PER_READING / span, 1),
        "gaps_over_1_minute": int(gaps.sum()),
        "gaps_over_1_hour": int(np.sum(steps > HOUR)),
        "hours_missing_in_gaps": round(float(steps[gaps].sum()) / HOUR),
        "longest_gap_hours": round(float(steps[longest]) / HOUR, 1),
        "longest_gap_from": moment(data.seconds[longest]),
    }


def check_page_claims(data: Readings) -> dict[str, Any]:
    loaded = data.signal("DV_eletric") == 1
    current, tp2, tp3 = (data.signal(name) for name in ("Motor_current", "TP2", "TP3"))
    dropped = np.all([data.signal(name) == 0 for name in DIGITAL], axis=0)
    contradiction = loaded & (tp2 < 1)
    february = data.between("2020-02-01", "2020-03-01")

    def hours(mask: np.ndarray) -> float:
        return round(int(mask.sum()) * SECONDS_PER_READING / HOUR, 1)

    return {
        "percent_oil_level_on": round(100 * float(data.signal("Oil_level").mean()), 1),
        "constant_in_february": [s for s in SIGNALS if np.ptp(february.signal(s)) == 0],
        "median_current_under_load": round(float(np.median(current[loaded & (tp2 > 1)])), 1),
        "median_current_idling": round(float(np.median(current[~loaded & (current > 2)])), 1),
        "percent_dv_pressure_near_zero_when_not_loaded": round(
            100 * float(np.mean(np.abs(data.signal("DV_pressure")[~loaded]) < 0.1)), 1
        ),
        "percent_comp_mirrors_load": round(
            100 * float(np.mean(data.signal("COMP") == 1 - data.signal("DV_eletric"))), 1
        ),
        "percent_tp3_under_7_bar_when_lps_on": round(
            100 * float(np.mean(tp3[data.signal("LPS") == 1] < 7)), 1
        ),
        "hours_all_digital_signals_zero": hours(dropped),
        "hours_load_signal_on_without_pressure": hours(contradiction),
    }


def check_long_runs(data: Readings) -> list[dict[str, Any]]:
    """Stretches of constant load, and whether each one is part of a reported failure."""
    found = []
    for first, last in runs(data.signal("DV_eletric") == 1, data.seconds):
        start, end = data.seconds[first], data.seconds[last]
        if end - start < LONG_RUN_HOURS * HOUR:
            continue
        failure = next(
            (f.number for f in FAILURES if start < to_seconds(f.end) and end > to_seconds(f.start)),
            None,
        )
        hours = round(float(end - start) / HOUR, 1)
        found.append(
            {"start": moment(start), "end": moment(end), "hours": hours, "failure": failure}
        )
    return found


def averages(data: Readings) -> dict[str, float | None]:
    return {s: round(float(data.signal(s).mean()), 2) if len(data) else None for s in SIGNALS}


def check_failures(data: Readings) -> list[dict[str, Any]]:
    result = []
    for failure in FAILURES:
        start, end = to_seconds(failure.start), to_seconds(failure.end)
        window = data.between(moment(start - 2 * DAY), moment(end))
        stretches = runs(window.signal("DV_eletric") == 1, window.seconds)
        lengths = window.seconds[stretches[:, 1]] - window.seconds[stretches[:, 0]]
        onset = int(window.seconds[stretches[np.argmax(lengths), 0]])
        during = data.between(failure.start, failure.end)
        result.append(
            {
                "number": failure.number,
                "reported_start": failure.start,
                "reported_end": failure.end,
                "percent_covered": round(100 * len(during) * SECONDS_PER_READING / (end - start)),
                "constant_load_from": moment(onset),
                "minutes_after_reported_start": round((onset - start) / 60),
                "day_before": averages(data.between(moment(start - DAY), failure.start)),
                "during": averages(during),
            }
        )
    return result


def style(axes: Any) -> None:
    axes.spines[["top", "right", "left"]].set_visible(False)
    axes.spines["bottom"].set_color(GRID)
    axes.tick_params(length=0, colors=MUTED, labelsize=8)
    axes.grid(axis="y", color=GRID, linewidth=1)
    axes.set_axisbelow(True)


def draw_timeline(data: Readings, long_runs: list[dict[str, Any]], path: Path) -> None:
    day = data.seconds // DAY
    days, position = np.unique(day, return_inverse=True)
    percent = 100 * np.bincount(position, data.signal("DV_eletric")) / np.bincount(position)
    figure, axes = plt.subplots(figsize=(10, 3.4), layout="constrained")
    dates = days.astype("datetime64[D]")
    axes.bar(dates, percent, width=0.72, color=BLUE)
    style(axes)
    axes.set_ylim(0, 118)
    axes.set_yticks([0, 50, 100], ["0%", "50%", "100%"])
    axes.xaxis.set_major_locator(mdates.MonthLocator())
    axes.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    for failure in FAILURES:
        first = np.datetime64(failure.start[:10]) - np.timedelta64(12, "h")
        last = np.datetime64(failure.end[:10]) + np.timedelta64(12, "h")
        axes.axvspan(first, last, color=BAND, zorder=0)
        middle = first + (last - first) / 2
        axes.text(middle, 108, str(failure.number), ha="center", color=INK, fontsize=8)
    for run in (r for r in long_runs if r["failure"] is None):
        axes.plot(np.datetime64(run["start"][:10]), 103, marker="v", color=MUTED, markersize=5)
    axes.set_title(
        "Share of each day the compressor spent under load",
        loc="left", color=INK, fontsize=11, fontweight="bold",
    )  # fmt: skip
    axes.set_xlabel(
        f"Grey bands: reported failures 1 to 4. Triangles: {LONG_RUN_HOURS} hours or more of "
        "constant load that nobody reported. Missing bars: no data.",
        loc="left", color=MUTED, fontsize=8,
    )  # fmt: skip
    figure.savefig(path, dpi=150)
    plt.close(figure)


def draw_failures(data: Readings, path: Path) -> None:
    panels = {
        "DV_eletric": ("Under load", 100, "%", (0, 105)),
        "DV_pressure": ("DV pressure", 1, " bar", (-0.3, 3)),
        "TP3": ("TP3 pressure", 1, " bar", (6, 10.5)),
        "Oil_temperature": ("Oil temperature", 1, " °C", (40, 90)),
    }
    february = data.between("2020-02-01", "2020-03-01")
    figure, grid = plt.subplots(
        len(panels),
        len(FAILURES),
        figsize=(10, 7),
        sharex="col",
        sharey="row",
        layout="constrained",
    )
    for column, failure in enumerate(FAILURES):
        start, end = to_seconds(failure.start), to_seconds(failure.end)
        window = data.between(moment(start - 2 * DAY), moment(start + 3 * DAY))
        hour = (window.seconds - start) // HOUR
        for row, (name, (label, factor, unit, limits)) in enumerate(panels.items()):
            axes = grid[row][column]
            hourly = np.full(5 * 24, np.nan)
            for index in np.unique(hour):
                hourly[index + 48] = factor * window.signal(name)[hour == index].mean()
            axes.axvspan(0, (end - start) / DAY, color=BAND, zorder=0)
            axes.plot((np.arange(5 * 24) - 47.5) / 24, hourly, color=BLUE, linewidth=2)
            normal = factor * february.signal(name).mean()
            axes.axhline(normal, color=MUTED, linewidth=1.5, dashes=(4, 2.7), zorder=1)
            style(axes)
            axes.set_ylim(*limits)
            axes.yaxis.set_major_locator(mpl.ticker.MaxNLocator(3))
            axes.yaxis.set_major_formatter(lambda value, _, unit=unit: f"{value:g}{unit}")
            if column == 0:
                axes.set_ylabel(label, color=INK, fontsize=9)
            if row == 0:
                axes.set_title(f"Failure {failure.number}", color=INK, fontsize=10, loc="left")
        grid[-1][column].set_xticks(range(-2, 4))
    figure.suptitle(
        "Hourly averages around each reported failure", x=0.01, ha="left", color=INK, fontsize=11,
        fontweight="bold",
    )  # fmt: skip
    figure.supxlabel(
        "Days from the reported start. Grey: reported failure. Dashed: February average. "
        "Breaks: no data.",
        x=0.01, ha="left", color=MUTED, fontsize=8,
    )  # fmt: skip
    figure.savefig(path, dpi=150)
    plt.close(figure)


def table(header: list[str], rows: list[list[Any]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def signed(minutes: int) -> str:
    return f"{abs(minutes)} minutes {'after' if minutes > 0 else 'before'}"


def render(found: dict[str, Any]) -> str:
    s, page, failures = found["sampling"], found["page_claims"], found["failures"]
    unreported = [r for r in found["long_runs"] if r["failure"] is None]
    threshold_runs = [r for r in unreported if "2020-03-01" <= r["start"] < "2020-04-16"]
    disagreements = table(
        ["The page says", "The file says"],
        [
            [
                "Logged at 1 Hz, and further down, collected at 0.1 Hz",
                f"0.1 Hz. The usual step is {s['median_step_seconds']:g} seconds, and "
                f"{s['percent_of_steps_9_to_13_seconds']}% of steps are 9 to 13 seconds",
            ],
            [
                "No missing values",
                f"No empty cells, but only {s['percent_of_time_covered']}% of the time is covered. "
                f"There are {s['gaps_over_1_minute']} gaps of over a minute, "
                f"{s['gaps_over_1_hour']} of them over an hour. The longest is "
                f"{s['longest_gap_hours']} hours, from {s['longest_gap_from']}",
            ],
            ["February to August 2020", f"It runs to {s['last']}"],
            [
                "The second failure is numbered 1, with maintenance on 30 April",
                "The constant load is on 29 and 30 May, as in the start and end columns, so the "
                "note should say 30 May",
            ],
            [
                "`Oil_level` is active when the oil is low",
                f"It is active {page['percent_oil_level_on']}% of the time, so active probably "
                "means the level is fine",
            ],
            [
                "`DV_pressure` at zero means the compressor is under load",
                f"It is also near zero in {page['percent_dv_pressure_near_zero_when_not_loaded']}% "
                "of readings that are not under load, so zero tells you nothing",
            ],
            [
                "The motor draws about 7 A under load",
                f"The median is {page['median_current_under_load']} A under load and "
                f"{page['median_current_idling']} A when idling",
            ],
            ["The data was normalised", "Values are in bar, °C and A"],
        ],
    )  # fmt: skip
    onsets = table(
        ["Failure", "Reported start", "Reported end", "Constant load began", "Data during it"],
        [
            [
                f["number"], f["reported_start"], f["reported_end"],
                f"{f['constant_load_from']} ({signed(f['minutes_after_reported_start'])})",
                f"{min(f['percent_covered'], 100)}%",
            ]
            for f in failures
        ],
    )  # fmt: skip
    signals = table(
        [
            "Signal",
            "Feb",
            *(f"{f['number']}: {when}" for f in failures for when in ("before", "during")),
        ],
        [
            [f"`{name}`", found["february"][name]]
            + [f[when][name] for f in failures for when in ("day_before", "during")]
            for name in SIGNALS
        ],
    )
    long_runs = table(
        ["From", "To", "Hours", "Reported?"],
        [
            [r["start"], r["end"], r["hours"], f"Failure {r['failure']}" if r["failure"] else "No"]
            for r in found["long_runs"]
        ],
    )
    constant = " and ".join(f"`{name}`" for name in page["constant_in_february"])
    return f"""# What is really in MetroPT-3

Written by `uv run python -m training.check_data`. Don't edit it by hand: change the script.

The file has {s["rows"]:,} readings from {s["first"]} to {s["last"]}. They are in time order, with
{s["duplicate_times"]} repeated times and {s["out_of_order"]} out of order.

![Time under load per day](img/timeline.png)

## What matters for this project

1. **A failure looks like constant load, and there may be little warning.** In all four, the
   compressor ends up running under load without a break, starting close to the reported time.
   Only failure 4 clearly built up: the compressor was under load
   {100 * failures[3]["day_before"]["DV_eletric"]:.0f}% of the day before, against
   {100 * found["february"]["DV_eletric"]:.0f}% in February.
2. **The quiet months are not all quiet.** {len(unreported)} more stretches of {LONG_RUN_HOURS}
   hours or more look the same, and nobody reported a failure. {len(threshold_runs)} of them fall
   between 1 March and 15 April, the period that sets the alert threshold.
3. **The on/off signals can't always be trusted.** For {page["hours_all_digital_signals_zero"]}
   hours all eight read 0 at once, although `COMP` and `DV_eletric` should be opposites. Some of
   that is on the day before failure 1. For another
   {page["hours_load_signal_on_without_pressure"]} hours the load signal says "loaded" while the
   compressor makes no pressure.
4. **February doesn't show everything that is normal.** {constant} never change in February, and
   do later.
5. **The sensors and the failure reports seem to share a clock,** because the constant load starts
   so close to the reported times.

## Where the file disagrees with the dataset page

{disagreements}

`COMP` is the mirror image of `DV_eletric` in {page["percent_comp_mirrors_load"]}% of readings, as
the page says it should be. `LPS` should mean less than 7 bar, and `TP3` is under 7 bar in
{page["percent_tp3_under_7_bar_when_lps_on"]}% of the readings where it is on.

## The four failures

{onsets}

![Signals around each failure](img/failures.png)

Averages for February, for the 24 hours before each reported start, and during each failure:

{signals}

## Every stretch of {LONG_RUN_HOURS} hours or more under constant load

{long_runs}

## Source

Davari, N., Veloso, B., Ribeiro, R. and Gama, J. (2021). MetroPT-3 Dataset. UCI Machine Learning
Repository. https://doi.org/10.24432/C5VW3R. Licence: CC BY 4.0.
"""


def main() -> None:
    data = load()
    long_runs = check_long_runs(data)
    found = {
        "sampling": check_sampling(data),
        "page_claims": check_page_claims(data),
        "february": averages(data.between("2020-02-01", "2020-03-01")),
        "failures": check_failures(data),
        "long_runs": long_runs,
    }
    CHARTS.mkdir(parents=True, exist_ok=True)
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8", newline="\n")
    REPORT.write_text(render(found), encoding="utf-8", newline="\n")
    draw_timeline(data, long_runs, CHARTS / "timeline.png")
    draw_failures(data, CHARTS / "failures.png")
    print(f"Wrote {REPORT.relative_to(ROOT)}, its charts, and {RESULTS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
