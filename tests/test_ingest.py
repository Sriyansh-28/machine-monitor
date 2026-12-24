from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from conftest import AddDevice, state_of
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from machine_monitor.database import devices, minutes
from machine_monitor.signals import ANALOG, DIGITAL

NOON = datetime(2020, 3, 1, 12, 0, tzinfo=UTC)


def reading(at: datetime, **changes: Any) -> dict[str, Any]:
    values = dict.fromkeys(ANALOG, 1.5) | dict.fromkeys(DIGITAL, 0)
    return {"ts": at.isoformat(), **values, **changes}


def batch(count: int, start: datetime = NOON) -> list[dict[str, Any]]:
    return [reading(start + timedelta(seconds=10 * i), TP2=round(i / 100, 2)) for i in range(count)]


def send(client: TestClient, key: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    response = client.post(
        "/v1/readings", json={"readings": rows}, headers={"Authorization": f"Bearer {key}"}
    )
    assert response.status_code == 200, response.text
    return response.json()


# Each device has its own key and can only write its own readings.


@pytest.mark.parametrize("header", [None, "Bearer wrong", "Bearer ", "Basic abc"])
def test_a_missing_or_wrong_key_is_refused(client: TestClient, header: str | None) -> None:
    headers = {"Authorization": header} if header else {}
    response = client.post("/v1/readings", json={"readings": batch(1)}, headers=headers)
    assert response.status_code == 401


def test_readings_belong_to_the_device_whose_key_sent_them(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    first, second = add_device("first"), add_device("second")
    send(client, first.key, batch(3))
    assert len(state_of(engine, first.id)["readings"]) == 3
    assert state_of(engine, second.id)["readings"] == []


def test_a_device_cannot_name_another_device(client: TestClient, add_device: AddDevice) -> None:
    first, second = add_device("first"), add_device("second")
    response = client.post(
        "/v1/readings",
        json={"device_id": second.id, "readings": batch(1)},
        headers={"Authorization": f"Bearer {first.key}"},
    )
    assert response.status_code == 422


def test_the_key_itself_is_not_stored(engine: Engine, add_device: AddDevice) -> None:
    device = add_device("first")
    with engine.connect() as conn:
        row = conn.execute(select(devices)).one()
    assert device.key not in str(row)
    assert device.key.encode() not in row.key_hash


# Sending the same batch twice changes nothing.


def test_a_repeated_batch_changes_nothing(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("one")
    assert send(client, device.key, batch(20))["stored"] == 20
    before = state_of(engine, device.id)
    again = send(client, device.key, batch(20))
    assert (again["stored"], again["duplicates"], again["conflicts"]) == (0, 20, 0)
    assert state_of(engine, device.id) == before


def test_an_overlapping_batch_adds_only_what_is_new(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("one")
    send(client, device.key, batch(10))
    result = send(client, device.key, batch(15))
    assert (result["stored"], result["duplicates"]) == (5, 10)


def test_a_repeat_inside_one_batch_is_stored_once(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("one")
    result = send(client, device.key, batch(5) + batch(5))
    assert (result["stored"], result["duplicates"]) == (5, 5)
    assert len(state_of(engine, device.id)["readings"]) == 5


def test_a_different_reading_for_the_same_time_is_reported_and_not_stored(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("one")
    send(client, device.key, [reading(NOON, TP2=1)])
    before = state_of(engine, device.id)
    result = send(client, device.key, [reading(NOON, TP2=2)])
    assert (result["stored"], result["duplicates"], result["conflicts"]) == (0, 0, 1)
    assert state_of(engine, device.id) == before


def test_the_same_batch_sent_at_the_same_time_is_stored_once(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("one")
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: send(client, device.key, batch(60)), range(4)))
    assert sum(result["stored"] for result in results) == 60
    with engine.connect() as conn:
        assert [row.count for row in conn.execute(select(minutes))] == [6] * 10


# Late and out-of-order readings are handled by the time on the reading.


def test_late_and_shuffled_batches_end_in_the_same_state(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    clean, late = add_device("clean"), add_device("late")
    rows = batch(90)
    send(client, clean.key, rows)
    for part in (rows[60:][::-1], rows[:25], rows[40:60], rows[25:40][::-1]):
        send(client, late.key, part)
    assert state_of(engine, late.id) == state_of(engine, clean.id)


def test_the_same_moment_in_another_time_zone_is_the_same_reading(
    client: TestClient, add_device: AddDevice
) -> None:
    device = add_device("one")
    send(client, device.key, [reading(NOON)])
    result = send(client, device.key, [reading(NOON) | {"ts": "2020-03-01T17:30:00+05:30"}])
    assert result["duplicates"] == 1


# Checks on what comes in.


def test_a_reading_from_the_future_is_refused(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    """One wrong clock must not make every honest reading look a century old."""
    device = add_device("one")
    now = datetime.now(UTC)
    result = send(client, device.key, [reading(now + timedelta(days=1)), reading(now)])
    assert result["stored"] == 1
    assert result["rejected"] == {"too_old": 0, "in_future": 1, "out_of_range": 0}


def test_older_than_a_week_before_the_newest_is_refused_and_removed(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    """Raw readings are kept for a week, so an older one can't be checked for repeats."""
    device = add_device("one")
    send(client, device.key, batch(6))
    result = send(client, device.key, [reading(NOON + timedelta(days=8)), reading(NOON)])
    assert (result["stored"], result["rejected"]["too_old"]) == (1, 1)
    state = state_of(engine, device.id)
    assert len(state["readings"]) == 1
    assert len(state["minutes"]) == 2  # the per-minute sums are kept for longer


def test_an_impossible_value_is_refused_without_losing_the_rest(
    client: TestClient, add_device: AddDevice
) -> None:
    rows = batch(3)
    rows[1]["Oil_temperature"] = 5000
    result = send(client, add_device("one").key, rows)
    assert (result["stored"], result["rejected"]["out_of_range"]) == (2, 1)


@pytest.mark.parametrize(
    "change",
    [
        {"ts": "2020-03-01T12:00:00"},  # no time zone, so the moment is a guess
        {"COMP": 2},
        {"COMP": 0.5},
        {"TP2": None},
        {"TP2": "1.5"},
        {"unknown": 1},
    ],
)
def test_a_malformed_reading_is_refused(
    client: TestClient, add_device: AddDevice, change: dict[str, Any]
) -> None:
    headers = {"Authorization": f"Bearer {add_device('one').key}"}
    body = {"readings": [reading(NOON) | change]}
    assert client.post("/v1/readings", json=body, headers=headers).status_code == 422


def test_a_refusal_says_where_the_problem_is_without_sending_the_batch_back(
    client: TestClient, add_device: AddDevice
) -> None:
    rows = batch(500)
    for row in rows[100:]:
        row["COMP"] = 7
    headers = {"Authorization": f"Bearer {add_device('one').key}"}
    response = client.post("/v1/readings", json={"readings": rows}, headers=headers)
    assert response.json()["detail"][0]["loc"] == ["body", "readings", 100, "COMP"]
    assert len(response.content) < 2000


def test_not_a_number_is_refused(client: TestClient, add_device: AddDevice) -> None:
    """Python's JSON parser accepts NaN, and one NaN would poison every average."""
    headers = {"Authorization": f"Bearer {add_device('one').key}"}
    body = '{"readings": [' + str(reading(NOON)).replace("'", '"').replace("1.5", "NaN", 1) + "]}"
    assert client.post("/v1/readings", content=body, headers=headers).status_code == 422


def test_batches_have_a_size_limit(client: TestClient, add_device: AddDevice) -> None:
    headers = {"Authorization": f"Bearer {add_device('one').key}"}
    body = {"readings": batch(1001)}
    assert client.post("/v1/readings", json=body, headers=headers).status_code == 422
    huge = client.post("/v1/readings", content=b" " * 2_000_000, headers=headers)
    assert huge.status_code == 413
