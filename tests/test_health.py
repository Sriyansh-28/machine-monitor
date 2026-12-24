from fastapi.testclient import TestClient

from machine_monitor.app import create_app
from machine_monitor.settings import Settings

NOTHING_LISTENS_HERE = "postgresql://postgres@127.0.0.1:1/nothing_test"


def test_ready_when_the_database_is_migrated(client: TestClient) -> None:
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_without_a_database_the_process_is_up_but_not_ready() -> None:
    settings = Settings(_env_file=None, app_env="test", database_url=NOTHING_LISTENS_HERE)
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").status_code == 200
        response = client.get("/readyz")
    assert response.status_code == 503
    assert "127.0.0.1" not in response.text  # the reply says nothing about our infrastructure
