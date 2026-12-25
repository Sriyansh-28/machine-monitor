from machine_monitor.alerting import Episode
from training.failures import Failure
from training.score import false_alarms, judge, model_is_better

FAILURE = Failure(1, "2020-05-10 00:00", "2020-05-10 12:00")
DAY = 24 * 60
START = 26_484_480  # 10 May 2020 00:00, in minutes since 1970


def alerts(*opened: int) -> list[Episode]:
    return [Episode(minute, None) for minute in opened]


def test_an_alert_in_the_window_catches_the_failure() -> None:
    result = judge(FAILURE, alerts(START - 90, START + 30))
    assert result["caught"]
    assert result["lead_minutes"] == 90


def test_an_alert_after_the_start_has_a_negative_lead() -> None:
    assert judge(FAILURE, alerts(START + 45))["lead_minutes"] == -45


def test_the_window_is_48_hours_before_the_start_until_the_end() -> None:
    assert judge(FAILURE, alerts(START - 2 * DAY))["caught"]
    assert judge(FAILURE, alerts(START + 12 * 60))["caught"]
    assert not judge(FAILURE, alerts(START - 2 * DAY - 1))["caught"]
    assert not judge(FAILURE, alerts(START + 12 * 60 + 1))["caught"]


def test_it_says_when_an_early_alert_closed_before_the_failure() -> None:
    early = [Episode(START - 600, START - 500), Episode(START + 30, None)]
    assert judge(FAILURE, early)["closed_before_the_start"]
    assert not judge(FAILURE, [Episode(START - 600, START + 5)])["closed_before_the_start"]


def test_alerts_outside_every_window_are_false() -> None:
    inside, before, after = START, START - 3 * DAY, START + DAY
    assert false_alarms([before, inside, after], (FAILURE,)) == [before, after]


def test_the_model_ships_only_if_it_is_better_without_being_worse() -> None:
    rule = {"caught": 3, "false_alarms": 4}
    assert model_is_better({"caught": 4, "false_alarms": 4}, rule)
    assert model_is_better({"caught": 3, "false_alarms": 3}, rule)
    assert not model_is_better({"caught": 3, "false_alarms": 4}, rule)  # a tie
    assert not model_is_better({"caught": 4, "false_alarms": 5}, rule)  # each wins one
