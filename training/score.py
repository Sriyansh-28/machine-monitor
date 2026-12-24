"""Score the rule and the model on the four failures, and choose which one ships.

    uv run python -m training.score

The definitions are in docs/definitions.md. Writes results/score.json, docs/results.md, and the
winner to src/machine_monitor/detector.json, which is the file the live service uses.
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from machine_monitor.alerting import Episode, find_episodes
from machine_monitor.detector import Detector
from machine_monitor.features import FEATURES, minute_sums, window_features
from training.dataset import load, to_seconds
from training.failures import FAILURES, Failure
from training.train import MINUTES_PER_WEEK, MODELS, SCORE_FROM

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = ROOT / "src" / "machine_monitor" / "detector.json"
RESULTS = ROOT / "results" / "score.json"
REPORT = ROOT / "docs" / "results.md"
WARNING_MINUTES = 48 * 60


def to_minute(moment: str) -> int:
    return to_seconds(moment) // 60


def show(minute: int) -> str:
    return str(np.datetime64(minute, "m")).replace("T", " ")


def in_window(minute: int, failure: Failure) -> bool:
    return to_minute(failure.start) - WARNING_MINUTES <= minute <= to_minute(failure.end)


def judge(failure: Failure, episodes: Sequence[Episode]) -> dict[str, Any]:
    alert = next((e for e in episodes if in_window(e.opened_at, failure)), None)
    first = alert.opened_at if alert else None
    start = to_minute(failure.start)
    return {
        "failure": failure.number,
        "reported_start": failure.start,
        "reported_end": failure.end,
        "caught": first is not None,
        "opened_at": None if first is None else show(first),
        "lead_minutes": None if first is None else start - first,
        "closed_before_the_start": bool(alert and alert.closed_at and alert.closed_at <= start),
    }


def false_alarms(opened: Sequence[int], failures: Sequence[Failure] = FAILURES) -> list[int]:
    return [minute for minute in opened if not any(in_window(minute, f) for f in failures)]


def model_is_better(model: dict[str, Any], rule: dict[str, Any]) -> bool:
    """At least as good on both counts, and better on one."""
    no_worse = model["caught"] >= rule["caught"] and model["false_alarms"] <= rule["false_alarms"]
    differs = (model["caught"], model["false_alarms"]) != (rule["caught"], rule["false_alarms"])
    return no_worse and differs


def score(detector: Detector, minutes: np.ndarray, features: np.ndarray) -> dict[str, Any]:
    scores = detector.score(features)
    start = to_minute(SCORE_FROM)
    episodes = [e for e in find_episodes(minutes, scores, detector.limits) if e.opened_at >= start]
    opened = [e.opened_at for e in episodes]
    closed = {e.opened_at: e.closed_at for e in episodes}

    outside = minutes >= start
    for failure in FAILURES:
        first = to_minute(failure.start) - WARNING_MINUTES
        outside &= (minutes < first) | (minutes > to_minute(failure.end))
    weeks = float(np.sum(outside & ~np.isnan(scores)) / MINUTES_PER_WEEK)

    wrong = []
    for minute in false_alarms(opened):
        row = int(np.searchsorted(minutes, minute - 1))
        end = closed[minute]
        wrong.append(
            {
                "opened_at": show(minute),
                "open_hours": None if end is None else round((end - minute) / 60, 1),
                "percent_under_load": round(100 * features[row, FEATURES.index("under_load")]),
                "reasons": [reason.signal for reason in detector.reasons(features[row])],
            }
        )
    failures = [judge(failure, episodes) for failure in FAILURES]
    return {
        "version": detector.version,
        "open_above": detector.limits.open_above,
        "close_below": detector.limits.close_below,
        "failures": failures,
        "caught": sum(result["caught"] for result in failures),
        "false_alarms": len(wrong),
        "weeks_judged": round(weeks, 2),
        "false_alarms_per_week": round(len(wrong) / weeks, 2),
        "false_alarm_list": wrong,
    }


def lead(result: dict[str, Any]) -> str:
    minutes = result["lead_minutes"]
    if minutes is None:
        return "Missed"
    size = f"{abs(minutes) // 60} h {abs(minutes) % 60:02d} min"
    note = ", but it closed again before the start" if result["closed_before_the_start"] else ""
    return f"{size} {'before' if minutes > 0 else 'after'}{note}"


def render(found: dict[str, Any]) -> str:
    rule, model = found["rule"], found["model"]
    rows = "\n".join(
        f"| {a['failure']} | {a['reported_start']} | {a['reported_end']} | {lead(a)} | {lead(b)} |"
        for a, b in zip(rule["failures"], model["failures"], strict=True)
    )

    def listing(result: dict[str, Any]) -> str:
        return "\n".join(
            f"| {alarm['opened_at']} | {alarm['open_hours']} | {alarm['percent_under_load']}% "
            f"| {', '.join(alarm['reasons'])} |"
            for alarm in result["false_alarm_list"]
        )

    head = "| Opened | Hours open | Time under load, last 4 h | Top signals |\n|---|---|---|---|"
    return f"""# Results

Written by `uv run python -m training.score`. Don't edit it by hand: change the script. The
[definitions](definitions.md) were fixed before this was run.

**{found["shipped"].capitalize()} ships** (`{found[found["shipped"]]["version"]}`).

## The four failures

When the first alert opened, compared with the reported start:

| Failure | Reported start | Reported end | Rule | Model |
|---|---|---|---|---|
{rows}

An early alert that closed again counts as caught under the definitions, but it may be luck: it
could have been about something else.

| | Rule | Model |
|---|---|---|
| Failures caught | {rule["caught"]} of 4 | {model["caught"]} of 4 |
| False alarms | {rule["false_alarms"]} | {model["false_alarms"]} |
| Weeks judged | {rule["weeks_judged"]} | {model["weeks_judged"]} |
| False alarms per week | {rule["false_alarms_per_week"]} | {model["false_alarms_per_week"]} |

## Every false alarm

A false alarm is any alert outside the four failure windows, including the ones where the machine
was clearly doing something unusual.

**Rule**

{head}
{listing(rule)}

**Model**

{head}
{listing(model)}
"""


def main() -> None:
    data = load()
    minutes = minute_sums(data.seconds, data.values)
    features = window_features(minutes)
    detectors = {kind: Detector.load(MODELS / f"{kind}.json") for kind in ("rule", "model")}
    found: dict[str, Any] = {
        kind: score(detector, minutes.minute, features) for kind, detector in detectors.items()
    }
    found["shipped"] = "model" if model_is_better(found["model"], found["rule"]) else "rule"
    detectors[found["shipped"]].save(SHIPPED)
    RESULTS.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8", newline="\n")
    REPORT.write_text(render(found), encoding="utf-8", newline="\n")
    print(REPORT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
