"""Shared fixtures. Every test that touches the database uses a real Postgres."""

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import Engine, make_url, select, text

from machine_monitor.app import create_app
from machine_monitor.database import alerts, make_engine, metadata, minutes, readings
from machine_monitor.keys import add_device as register
from machine_monitor.keys import add_operator
from machine_monitor.settings import Settings
from training.dataset import Readings, load

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TEST_URL = "postgresql+psycopg://postgres@127.0.0.1:5440/machine_monitor_test"


def database_url_for(worker: str) -> str:
    """Each parallel worker gets its own database, so they can't wipe each other's rows."""
    url = make_url(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL))
    if not (url.database or "").endswith("_test"):
        pytest.exit("The tests wipe their database, so its name must end in _test", returncode=2)
    if worker != "master":
        url = url.set(database=url.database.removesuffix("_test") + f"_{worker}_test")
    return url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


def alembic_config(database_url: str) -> Config:
    config = Config(ROOT / "alembic.ini")
    config.attributes.update(database_url=database_url, quiet=True)
    return config


def create_empty_database(database_url: str) -> None:
    url = make_url(database_url)
    admin = url.set(drivername="postgresql", database="postgres")
    with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True) as conn:
        name = sql.Identifier(url.database)
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(name))


@pytest.fixture(scope="session")
def settings(worker_id: str) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=database_url_for(worker_id),
        secret_key="a-secret-that-only-the-tests-use-0123456789",
    )


@pytest.fixture(scope="session")
def migrated_engine(settings: Settings) -> Iterator[Engine]:
    create_empty_database(settings.database_url)
    command.upgrade(alembic_config(settings.database_url), "head")
    engine = make_engine(settings.database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def engine(migrated_engine: Engine) -> Engine:
    """A migrated database with no rows in it."""
    tables = ", ".join(table.name for table in metadata.sorted_tables)
    with migrated_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    return migrated_engine


@pytest.fixture
def client(engine: Engine, settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


class Device(NamedTuple):
    id: int
    key: str


@pytest.fixture(scope="session")
def dataset() -> Readings:
    """The real MetroPT-3. Without it these tests fail, because skipping them would hide it."""
    try:
        return load()
    except SystemExit as error:
        pytest.fail(str(error))


AddDevice = Callable[[str], Device]


@pytest.fixture
def add_device(engine: Engine, settings: Settings) -> AddDevice:
    def add(name: str) -> Device:
        with engine.begin() as conn:
            return Device(*register(conn, settings.secret_key, name))

    return add


@pytest.fixture
def operator(engine: Engine, settings: Settings) -> Callable[..., dict[str, str]]:
    """Adds a person and returns the headers that identify them."""

    def add(name: str = "Asha", device_id: int | None = None) -> dict[str, str]:
        with engine.begin() as conn:
            key = add_operator(conn, settings.secret_key, name, device_id)
        return {"Authorization": f"Bearer {key}"}

    return add


def state_of(engine: Engine, device_id: int) -> dict[str, list[Any]]:
    """Everything the service derived for one device, without the device's own number."""
    state = {}
    with engine.connect() as conn:
        for table, moment in ((readings, readings.c.ts), (minutes, minutes.c.minute)):
            columns = [column for column in table.c if column.name != "device_id"]
            query = select(*columns).where(table.c.device_id == device_id).order_by(moment)
            state[table.name] = [tuple(row) for row in conn.execute(query)]
        # Alerts, without their number, when they were noticed, and those that were withdrawn.
        hidden = {"id", "device_id", "created_at", "withdrawn"}
        columns = [column for column in alerts.c if column.name not in hidden]
        query = select(*columns).where(alerts.c.device_id == device_id, ~alerts.c.withdrawn)
        state["alerts"] = [tuple(row) for row in conn.execute(query.order_by(alerts.c.opened_at))]
    return state
