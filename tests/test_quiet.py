import asyncio
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from conftest import AddDevice
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, insert, select, update
from test_ingest import batch, send

from machine_monitor import quiet
from machine_monitor.app import create_app
from machine_monitor.database import alerts, devices
from machine_monitor.quiet import open_quiet_alerts
from machine_monitor.settings import Settings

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


def wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 20
    while not condition():
        assert time.monotonic() < deadline, "It never happened"
        time.sleep(0.02)


@pytest.fixture
def checks(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """When the service looked for silent devices. It looks far more often than in real life."""
    monkeypatch.setattr(quiet, "CHECK_EVERY_SECONDS", 0.05)
    moments: list[float] = []

    def note(_conn: object, _cursor: object, statement: str, *_: object) -> None:
        if statement.startswith("INSERT INTO alerts"):
            moments.append(time.monotonic())

    event.listen(Engine, "before_cursor_execute", note)
    yield moments
    event.remove(Engine, "before_cursor_execute", note)


def has_stopped(checks: list[float]) -> bool:
    return bool(checks) and time.monotonic() - checks[-1] > 1


def test_with_nothing_to_watch_the_service_lets_the_database_sleep(
    settings: Settings, checks: list[float]
) -> None:
    """One query a minute would use up the free database's hours before the month is over."""
    app = create_app(settings)
    with TestClient(app) as client:
        wait_for(lambda: has_stopped(checks))
        assert app.state.engine.pool.checkedin() == 0  # an open connection keeps it awake too
        so_far = len(checks)
        client.get("/healthz")
        time.sleep(0.5)
        assert len(checks) == so_far
        client.get("/v1/alerts")
        wait_for(lambda: len(checks) > so_far)
        wait_for(lambda: has_stopped(checks))


def test_a_device_is_watched_until_its_silence_is_reported(
    settings: Settings, engine: Engine, add_device: AddDevice, checks: list[float]
) -> None:
    device = add_device("one")
    with TestClient(create_app(settings)):
        wait_for(lambda: len(checks) >= 30)  # 1.5 seconds or more, and still looking
        with engine.begin() as conn:
            conn.execute(
                insert(alerts).values(
                    device_id=device.id, cause="quiet", opened_at=datetime.now(UTC), details={}
                )
            )
        wait_for(lambda: has_stopped(checks))


def test_time_spent_not_looking_is_not_the_devices_silence(
    engine: Engine, add_device: AddDevice, checks: list[float]
) -> None:
    quiet_after = timedelta(seconds=2)

    def opened() -> int:
        with engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(alerts)).scalar_one()

    async def scenario() -> None:
        request = asyncio.Event()
        watcher = asyncio.create_task(quiet.watch_for_silence(engine, quiet_after, request))
        await asyncio.to_thread(wait_for, lambda: has_stopped(checks))
        await asyncio.sleep(1.5)
        device = add_device("one")
        with engine.begin() as conn:
            old = update(devices).where(devices.c.id == device.id).values(created_at=LONG_AGO)
            conn.execute(old)
        so_far = len(checks)
        request.set()
        await asyncio.to_thread(wait_for, lambda: len(checks) > so_far + 1)
        assert opened() == 0
        await asyncio.to_thread(wait_for, lambda: opened() == 1)
        watcher.cancel()

    asyncio.run(scenario())
