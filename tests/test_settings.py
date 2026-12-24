import pytest
from pydantic import ValidationError

from machine_monitor.settings import DEFAULT_SECRET_KEY, Settings

GOOD_URL = "postgresql://someone:hunter2hunter2@db.example/monitor"
GOOD_SECRET = "s" * 32


def production(**overrides: str) -> Settings:
    values = {"app_env": "production", "database_url": GOOD_URL, "secret_key": GOOD_SECRET}
    return Settings(_env_file=None, **(values | overrides))


def test_development_works_without_any_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("APP_ENV", "DATABASE_URL", "SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert Settings(_env_file=None).app_env == "development"


def test_production_starts_with_real_values() -> None:
    assert production().app_env == "production"


@pytest.mark.parametrize("secret", ["", DEFAULT_SECRET_KEY, "too-short"])
def test_production_refuses_a_missing_default_or_short_secret(secret: str) -> None:
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        production(secret_key=secret)


def test_production_refuses_a_missing_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        Settings(_env_file=None, app_env="production", secret_key=GOOD_SECRET)


def test_the_refusal_never_prints_a_secret() -> None:
    """The error ends up in the host's logs, so it must not repeat the values it was given."""
    with pytest.raises(ValidationError) as refusal:
        production(secret_key="almost-a-secret")
    assert "almost-a-secret" not in str(refusal.value)
    assert "hunter2" not in str(refusal.value)


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_any_usual_postgres_url_selects_the_installed_driver(scheme: str) -> None:
    settings = production(database_url=f"{scheme}://u:p@db.example/monitor?sslmode=require")
    assert settings.database_url == "postgresql+psycopg://u:p@db.example/monitor?sslmode=require"
