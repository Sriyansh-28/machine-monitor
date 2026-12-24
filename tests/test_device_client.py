import json
from pathlib import Path

import pytest
from conftest import AddDevice, state_of
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_ingest import batch

from machine_monitor import device_client
from machine_monitor.device_client import DeviceClient, KeyRefused


class Server:
    """Answers with the next status from a list, or raises it."""

    def __init__(self, *answers: int | Exception) -> None:
        self.answers = list(answers)
        self.received: list[bytes] = []

    def __call__(self, url: str, body: bytes, key: str) -> int:
        self.received.append(body)
        answer = self.answers.pop(0) if self.answers else 200
        if isinstance(answer, Exception):
            raise answer
        return answer


def device(folder: Path, server: Server) -> DeviceClient:
    return DeviceClient("http://service", "key", folder, server)


@pytest.mark.parametrize("trouble", [TimeoutError(), ConnectionRefusedError(), 500, 503, 429])
def test_batches_wait_on_disk_until_the_service_confirms_them(
    tmp_path: Path, trouble: int | Exception
) -> None:
    server = Server(trouble)
    client = device(tmp_path, server)
    client.save([{"n": 1}])
    client.save([{"n": 2}])
    assert not client.flush()
    assert len(client.waiting()) == 2
    assert client.flush()
    assert client.waiting() == []
    sent = [json.loads(body)["readings"][0]["n"] for body in server.received]
    assert sent == [1, 1, 2]  # oldest first, and the unconfirmed one again


def test_batches_saved_in_the_same_instant_are_all_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Some clocks only tick every 15 ms, and a clock can also be set back."""
    ticks = iter([1000, 1000, 1000, 5])
    monkeypatch.setattr("machine_monitor.device_client.time.time_ns", lambda: next(ticks))
    server = Server()
    for n in range(4):
        device(tmp_path, server).save([{"n": n}])
    device(tmp_path, server).flush()
    assert [json.loads(body)["readings"][0]["n"] for body in server.received] == [0, 1, 2, 3]


def test_a_restart_loses_nothing(tmp_path: Path) -> None:
    device(tmp_path, Server()).save([{"n": 1}])
    server = Server()
    assert device(tmp_path, server).flush()
    assert len(server.received) == 1


def test_a_batch_that_was_cut_off_while_saving_is_never_sent(tmp_path: Path) -> None:
    client = device(tmp_path, Server())
    (tmp_path / "0001.json.part").write_text('{"readings": [')
    assert client.waiting() == []


def test_one_bad_batch_does_not_block_the_rest(tmp_path: Path) -> None:
    client = device(tmp_path, Server(422, 200))
    client.save([{"n": 1}])
    client.save([{"n": 2}])
    assert client.flush()
    assert client.waiting() == []
    assert len(list(client.refused.iterdir())) == 1  # kept for a person to look at


def test_a_refused_key_stops_and_keeps_the_batches(tmp_path: Path) -> None:
    client = device(tmp_path, Server(401))
    client.save([{"n": 1}])
    with pytest.raises(KeyRefused):
        client.flush()
    assert len(client.waiting()) == 1


def test_the_wait_grows_and_has_a_limit(tmp_path: Path) -> None:
    client = device(tmp_path, Server(*[503] * 20))
    client.save([{"n": 1}])
    waits = []
    for _ in range(20):
        client.flush()
        waits.append(client.seconds_to_wait())
    assert waits[0] <= 2
    assert 150 <= waits[-1] <= 300


def test_a_reply_that_got_lost_does_not_store_anything_twice(
    client: TestClient, engine: Engine, add_device: AddDevice, tmp_path: Path
) -> None:
    """The service stored the batch, but the device never heard back and sends it again."""
    lost_replies = [TimeoutError()]

    def flaky(url: str, body: bytes, key: str) -> int:
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        reply = client.post("/v1/readings", content=body, headers=headers)
        if lost_replies:
            raise lost_replies.pop()
        return reply.status_code

    account = add_device("one")
    sender = DeviceClient("http://service", account.key, tmp_path, flaky)
    sender.save(batch(12))
    assert not sender.flush()
    assert sender.flush()
    assert len(state_of(engine, account.id)["readings"]) == 12


def test_the_new_name_is_written_to_disk_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise a power cut just after saving could still lose the file on Linux."""
    synced: list[list[Path]] = []

    def note(folder: Path) -> None:
        synced.append(sorted(folder.glob("*.json")))

    monkeypatch.setattr(device_client, "sync_folder", note, raising=False)
    client = device(tmp_path, Server())
    client.save([{"n": 1}])
    assert synced == [client.waiting()]
