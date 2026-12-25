"""Start the service in the container: apply the migrations, then answer requests.

    python -m machine_monitor.serve

One program instead of two, because a free host starts it again after every quiet spell, and
loading the libraries twice made a visitor wait about twice as long.
"""

import os

import uvicorn
from alembic import command
from alembic.config import Config

from machine_monitor.app import create_app
from machine_monitor.settings import Settings


def main() -> None:
    settings = Settings()  # first, so that a missing secret stops everything
    command.upgrade(Config("alembic.ini"), "head")
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(create_app(settings), host="0.0.0.0", port=port)  # noqa: S104 (inside a container)


if __name__ == "__main__":
    main()
