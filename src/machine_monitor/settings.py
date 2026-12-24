"""Settings, read from environment variables or a local .env file."""

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres@127.0.0.1:5440/machine_monitor"
DEFAULT_SECRET_KEY = "development-only-secret-key-change-me"  # noqa: S105 (refused in production)
MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        # A refused start is logged by the host. Never echo the values that were refused.
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = DEFAULT_DATABASE_URL
    secret_key: SecretStr = SecretStr(DEFAULT_SECRET_KEY)
    # A device that sends nothing for this long gets an alert.
    quiet_after_minutes: int = Field(default=15, ge=1)
    # A demo device takes about 8 MB (measured), and the free database holds 1 GB.
    max_demo_devices: int = Field(default=60, ge=0)
    # The built web page and the demo readings. Without them, only the API is served.
    web_folder: Path = Path("web/dist")
    demo_folder: Path = Path("data/demo")

    @field_validator("database_url")
    @classmethod
    def select_installed_driver(cls, url: str) -> str:
        """Hosts hand out postgres:// or postgresql:// URLs. SQLAlchemy needs the driver named."""
        scheme, separator, rest = url.partition("://")
        if scheme in ("postgres", "postgresql"):
            return f"postgresql+psycopg{separator}{rest}"
        return url

    @model_validator(mode="after")
    def refuse_unsafe_production(self) -> Self:
        if self.app_env != "production":
            return self
        problems = []
        if self.database_url in ("", DEFAULT_DATABASE_URL):
            problems.append("DATABASE_URL is not set")
        secret = self.secret_key.get_secret_value()
        if secret in ("", DEFAULT_SECRET_KEY):
            problems.append("SECRET_KEY is missing or still the default")
        elif len(secret) < MIN_SECRET_LENGTH:
            problems.append(f"SECRET_KEY is shorter than {MIN_SECRET_LENGTH} characters")
        if problems:
            raise ValueError("Refusing to start in production: " + "; ".join(problems))
        return self
