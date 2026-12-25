import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from conftest import AddDevice
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from test_ingest import NOON, batch, send

from machine_monitor.app import create_app
from machine_monitor.database import devices, readings
from machine_monitor.demo import delete_expired
from machine_monitor.settings import Settings


def test_each_visitor_gets_a_private_device(client: TestClient) -> None:
    first, second = (client.post("/v1/demo").json() for _ in range(2))
    send(client, first["device_key"], batch(5))
    mine = {"Authorization": f"Bearer {second['operator_key']}"}
    assert [d["id"] for d in client.get("/v1/devices", headers=mine).json()] == [
        second["device_id"]
    ]
    url = f"/v1/devices/{first['device_id']}/scores"
    assert client.get(url, headers=mine).json()["minutes"] == []


def test_expired_demos_are_deleted_and_real_devices_never_are(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    real, demo = add_device("real"), client.post("/v1/demo").json()
    for key in (real.key, demo["device_key"]):
        send(client, key, batch(5))
    with engine.begin() as conn:
        delete_expired(conn, datetime.now(UTC) + timedelta(days=365))
        assert conn.execute(select(devices.c.id)).scalars().all() == [real.id]
        assert conn.execute(select(func.count()).select_from(readings)).scalar_one() == 5


def test_a_demo_can_only_store_so_much(client: TestClient, engine: Engine) -> None:
    demo = client.post("/v1/demo").json()
    with engine.begin() as conn:
        conn.execute(update(devices).values(readings_left=15))
    send(client, demo["device_key"], batch(10))
    headers = {"Authorization": f"Bearer {demo['device_key']}"}
    more = {"readings": batch(10, start=NOON + timedelta(hours=1))}
    assert client.post("/v1/readings", json=more, headers=headers).status_code == 403


def test_the_number_of_demos_is_limited_even_when_all_arrive_at_once(
    engine: Engine, settings: Settings
) -> None:
    limited = settings.model_copy(update={"max_demo_devices": 3})
    with TestClient(create_app(limited)) as client, ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: client.post("/v1/demo").status_code, range(8)))
    assert sorted(codes) == [201] * 3 + [503] * 5


def test_demo_readings_are_served_compressed(settings: Settings, tmp_path: Path) -> None:
    (tmp_path / "failure-1.json.gz").write_bytes(gzip.compress(json.dumps({"a": 1}).encode()))
    (tmp_path / "secret.txt").write_text("no")
    changed = settings.model_copy(update={"demo_folder": tmp_path})
    with TestClient(create_app(changed)) as client:
        reply = client.get("/demo/failure-1.json")
        assert reply.json() == {"a": 1}
        assert reply.headers["content-encoding"] == "gzip"
        assert client.get("/demo/failure-9.json").status_code == 404
        assert client.get("/demo/..%2Fsecret.json").status_code == 404


def test_a_batch_that_used_the_last_places_can_still_be_sent_again(
    client: TestClient, engine: Engine
) -> None:
    """The reply can get lost, and then the device sends the same batch once more."""
    demo = client.post("/v1/demo").json()
    with engine.begin() as conn:
        conn.execute(update(devices).values(readings_left=10))
    assert send(client, demo["device_key"], batch(10))["stored"] == 10
    assert send(client, demo["device_key"], batch(10))["duplicates"] == 10
