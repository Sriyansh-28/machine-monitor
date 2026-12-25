from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from conftest import AddDevice
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from test_ingest import batch, send

from machine_monitor.database import alerts, devices
from machine_monitor.quiet import open_quiet_alerts

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
LONG_AGO = NOW - timedelta(days=30)
QUIET_AFTER = timedelta(minutes=15)


def last_seen(engine: Engine, device_id: int, minutes_ago: float) -> None:
    moment = NOW - timedelta(minutes=minutes_ago)
    with engine.begin() as conn:
        conn.execute(update(devices).where(devices.c.id == device_id).values(last_seen_at=moment))


def check(engine: Engine, listening_since: datetime = LONG_AGO, now: datetime = NOW) -> int:
    with engine.begin() as conn:
        return open_quiet_alerts(conn, now, listening_since, QUIET_AFTER)


def test_only_the_silent_device_gets_an_alert(engine: Engine, add_device: AddDevice) -> None:
    silent, talking = add_device("silent"), add_device("talking")
    last_seen(engine, silent.id, 16)
    last_seen(engine, talking.id, 14)
    assert check(engine) == 1
    with engine.connect() as conn:
        alert = conn.execute(select(alerts)).one()
    assert (alert.device_id, alert.cause, alert.status) == (silent.id, "quiet", "open")


def test_a_device_that_stays_silent_keeps_one_alert(engine: Engine, add_device: AddDevice) -> None:
    last_seen(engine, add_device("silent").id, 60)
    assert [check(engine), check(engine)] == [1, 0]


def test_our_own_sleep_is_not_the_devices_silence(engine: Engine, add_device: AddDevice) -> None:
    last_seen(engine, add_device("one").id, 600)
    assert check(engine, listening_since=NOW - timedelta(minutes=1)) == 0
    assert check(engine, listening_since=NOW - timedelta(minutes=16)) == 1


def test_a_device_that_never_sent_anything_is_silent_too(
    engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("new")
    with engine.begin() as conn:
        conn.execute(update(devices).where(devices.c.id == device.id).values(created_at=LONG_AGO))
    assert check(engine) == 1


def test_the_alert_ends_when_the_device_is_back(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("one")
    last_seen(engine, device.id, 60)
    check(engine)
    send(client, device.key, batch(1))
    with engine.connect() as conn:
        assert conn.execute(select(alerts.c.status)).scalar_one() == "resolved"
    last_seen(engine, device.id, -60)
    assert check(engine, now=NOW + timedelta(hours=2)) == 1  # a later silence is a new alert


def test_resolving_a_quiet_alert_by_hand_does_not_bring_it_back(
    client: TestClient,
    engine: Engine,
    add_device: AddDevice,
    operator: Callable[..., dict[str, str]],
) -> None:
    """The device was taken away on purpose, and someone said so."""
    device = add_device("one")
    last_seen(engine, device.id, 60)
    check(engine)
    headers = operator()
    (alert,) = client.get("/v1/alerts", headers=headers).json()
    client.post(f"/v1/alerts/{alert['id']}/resolve", json={"note": "Retired"}, headers=headers)
    assert check(engine) == 0
