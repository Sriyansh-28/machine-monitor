"""What an operator can count on. The shipped rule scores time under load over four hours."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from conftest import AddDevice, Device, state_of
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import IntegrityError
from test_ingest import NOON, reading, send

from machine_monitor.database import alerts

Headers = dict[str, str]
OperatorFor = Callable[..., Headers]
STEP = 20  # seconds between readings, to keep these tests quick


def hours(start: float, end: float, loaded: bool, step: int = STEP) -> list[dict[str, Any]]:
    """Readings from start to end, in hours after noon."""
    first = NOON + timedelta(hours=start)
    count = round((end - start) * 3600 / step)
    moments = (first + timedelta(seconds=step * i) for i in range(count))
    return [reading(at, DV_eletric=int(loaded), Motor_current=5.9 * loaded) for at in moments]


QUIET_DAY, LEAK = hours(0, 5, loaded=False), hours(5, 9, loaded=True)
REPAIRED = hours(9, 14, loaded=False)


@pytest.fixture
def device(add_device: AddDevice) -> Device:
    return add_device("compressor")


def feed(client: TestClient, device: Device, rows: list[dict[str, Any]]) -> None:
    for start in range(0, len(rows), 900):
        send(client, device.key, rows[start : start + 900])


def listed(client: TestClient, headers: Headers) -> list[dict[str, Any]]:
    response = client.get("/v1/alerts", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def actions(alert: dict[str, Any]) -> list[tuple[str, str]]:
    return [(event["actor"], event["action"]) for event in alert["history"]]


def test_a_leak_opens_one_alert_that_explains_itself(
    client: TestClient, device: Device, operator: OperatorFor
) -> None:
    feed(client, device, QUIET_DAY + LEAK)
    (alert,) = listed(client, operator())
    assert (alert["cause"], alert["status"]) == ("failing", "open")
    assert alert["detector"].startswith("rule-")
    details = alert["details"]
    assert details["score"] > details["opens_above"] > details["closes_below"]
    assert details["values"]["under_load"] == details["score"]
    assert details["reasons"][0]["signal"] == "under_load"
    assert details["reasons"][0]["share"] == 1
    # 90 minutes of load pass the threshold (0.373 of 4 hours), and it takes ten in a row.
    opened = datetime.fromisoformat(alert["opened_at"]) - NOON
    assert timedelta(hours=6.5) < opened < timedelta(hours=6.75)


def test_the_history_says_who_did_what(
    client: TestClient, device: Device, operator: OperatorFor
) -> None:
    feed(client, device, QUIET_DAY + LEAK)
    asha = operator("Asha")
    (alert,) = listed(client, asha)
    url = f"/v1/alerts/{alert['id']}/acknowledge"
    reply = client.post(url, json={"note": "On my way"}, headers=asha)
    assert reply.json()["status"] == "acknowledged"
    feed(client, device, REPAIRED)
    (alert,) = listed(client, asha)
    assert alert["status"] == "resolved"
    assert actions(alert) == [
        ("system", "opened"),
        ("Asha", "acknowledged"),
        ("system", "resolved"),
    ]
    assert alert["history"][1]["note"] == "On my way"
    assert client.post(url, json={}, headers=asha).status_code == 409


def test_the_database_itself_refuses_a_second_open_alert(
    client: TestClient, engine: Engine, device: Device
) -> None:
    feed(client, device, QUIET_DAY + LEAK)
    copy = "INSERT INTO alerts (device_id, cause, opened_at) SELECT device_id, cause, now()"
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text(f"{copy} FROM alerts"))


def test_resolving_by_hand_holds_while_the_average_still_remembers_the_leak(
    client: TestClient, device: Device, operator: OperatorFor
) -> None:
    feed(client, device, QUIET_DAY + LEAK)
    asha = operator("Asha")
    (alert,) = listed(client, asha)
    client.post(f"/v1/alerts/{alert['id']}/resolve", json={"note": "Seal replaced"}, headers=asha)
    feed(client, device, REPAIRED)
    (alert,) = listed(client, asha)  # still one alert, and nobody was woken up again
    assert alert["status"] == "resolved"
    assert alert["ended_at"] is not None
    assert actions(alert) == [("system", "opened"), ("Asha", "resolved")]


def test_a_repair_that_did_not_work_opens_the_alert_again(
    client: TestClient, device: Device, operator: OperatorFor
) -> None:
    feed(client, device, QUIET_DAY + LEAK)
    asha = operator("Asha")
    (alert,) = listed(client, asha)
    client.post(f"/v1/alerts/{alert['id']}/resolve", json={}, headers=asha)
    feed(client, device, hours(9, 12.5, loaded=True))
    assert listed(client, asha)[0]["status"] == "resolved"
    feed(client, device, hours(12.5, 13.5, loaded=True))
    (alert,) = listed(client, asha)
    assert alert["status"] == "open"
    assert actions(alert)[-1] == ("system", "reopened")


def test_late_readings_withdraw_an_alert_that_should_not_have_opened(
    client: TestClient, engine: Engine, device: Device, operator: OperatorFor
) -> None:
    """Most of an unloaded hour and a half was stuck on the device, so load looked too high."""
    before, stuck = hours(0, 4, loaded=False, step=10), hours(4, 5.9, loaded=False, step=10)
    burst = hours(5.9, 7.1, loaded=True, step=10)
    feed(client, device, before + burst)
    (alert,) = listed(client, operator())
    assert alert["status"] == "open"
    feed(client, device, stuck)
    assert listed(client, operator()) == []
    with engine.connect() as conn:
        kept = conn.execute(select(alerts)).one()
    assert kept.withdrawn
    assert kept.status == "resolved"


def test_a_late_reading_that_changes_the_numbers_updates_the_explanation(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    """The alert opens at the same minute either way, but with a slightly different score."""
    clean, late = add_device("clean"), add_device("late")
    rows = hours(0, 5, loaded=False, step=10) + hours(5, 7, loaded=True, step=10)
    feed(client, clean, rows)
    held_back = rows.pop(1200)
    feed(client, late, rows)
    before = state_of(engine, late.id)["alerts"]
    send(client, late.key, [held_back])
    after, expected = state_of(engine, late.id)["alerts"], state_of(engine, clean.id)["alerts"]
    assert [row[2:4] for row in before] == [row[2:4] for row in expected]  # the same times
    assert before != expected
    assert after == expected


def test_alerts_do_not_depend_on_the_order_of_arrival(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    clean, late = add_device("clean"), add_device("late")
    rows = QUIET_DAY + LEAK + REPAIRED + hours(14, 18, loaded=True)
    feed(client, clean, rows)
    parts = [rows[i : i + 300] for i in range(0, len(rows), 300)]
    for part in parts[1::2] + parts[::2][::-1]:
        send(client, late.key, part)
    expected = state_of(engine, clean.id)
    assert len(expected["alerts"]) == 2
    assert state_of(engine, late.id) == expected


def test_people_only_see_and_touch_what_they_may(
    client: TestClient, add_device: AddDevice, operator: OperatorFor
) -> None:
    theirs, other = add_device("theirs"), add_device("other")
    feed(client, theirs, QUIET_DAY + LEAK)
    everyone, limited = operator("Asha"), operator("Ben", device_id=other.id)
    (alert,) = listed(client, everyone)
    assert listed(client, limited) == []
    assert [d["id"] for d in client.get("/v1/devices", headers=limited).json()] == [other.id]
    url = f"/v1/devices/{theirs.id}/scores"
    assert client.get(url, headers=limited).json()["minutes"] == []
    assert len(client.get(url, headers=everyone).json()["minutes"]) == 9 * 60 - 1
    url = f"/v1/alerts/{alert['id']}/acknowledge"
    assert client.post(url, json={}, headers=limited).status_code == 404
    # A device's key writes readings. It can't read alerts or act on them.
    key = {"Authorization": f"Bearer {theirs.key}"}
    assert client.get("/v1/alerts", headers=key).status_code == 401
    assert client.post(url, json={}, headers=key).status_code == 401


def test_the_device_list_says_how_each_one_is(
    client: TestClient, add_device: AddDevice, operator: OperatorFor
) -> None:
    ok, failing, new = add_device("ok"), add_device("failing"), add_device("new")
    feed(client, ok, QUIET_DAY)
    feed(client, failing, QUIET_DAY + LEAK)
    feed(client, new, hours(0, 0.5, loaded=False))
    status = {d["name"]: d["status"] for d in client.get("/v1/devices", headers=operator()).json()}
    assert status == {"ok": "ok", "failing": "failing", "new": "not enough data"}
