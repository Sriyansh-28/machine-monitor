"""Run a real Postgres 18 for development, without Docker and without admin rights.

    uv run python scripts/local_db.py start
    uv run python scripts/local_db.py stop
    uv run python scripts/local_db.py status

It listens on 127.0.0.1:5440 only, keeps its files in .pgdata/, and creates two databases:
machine_monitor for the app and machine_monitor_test for the tests, which wipe it.
Durability settings are left at their defaults, so timings measured here are honest.
"""

import argparse
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / ".pgdata"
LOG_FILE = DATA_DIR / "server.log"
PORT = 5440
DATABASES = ("machine_monitor", "machine_monitor_test")

# Small enough to share a laptop with 8 GB of RAM.
SERVER_SETTINGS = f"""
# Added by scripts/local_db.py
listen_addresses = '127.0.0.1'
port = {PORT}
max_connections = 60
shared_buffers = 64MB
"""


def binary(name: str) -> str:
    try:
        import pixeltable_pgserver
    except ImportError:
        sys.exit(
            "The bundled Postgres is only installed on Windows. Elsewhere, run:\n"
            "  docker compose up -d db"
        )
    folder = Path(pixeltable_pgserver.__file__).parent / "pginstall18" / "bin"
    return str(folder / f"{name}.exe")


def run(*command: str) -> subprocess.CompletedProcess[str]:
    """Run a Postgres tool without handing it our console, or the server would keep it open."""
    return subprocess.run(  # noqa: S603 (every argument comes from this file)
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )


def is_running() -> bool:
    return run(binary("pg_ctl"), "status", "-D", str(DATA_DIR)).returncode == 0


def create_cluster() -> None:
    # "trust" is safe here because the server only listens on this machine's loopback address.
    result = run(
        binary("initdb"),
        *("-D", str(DATA_DIR), "-U", "postgres", "--auth=trust"),
        *("--encoding=UTF8", "--locale=C"),
    )
    if result.returncode != 0:
        sys.exit(f"initdb failed. Delete {DATA_DIR} and try again.")
    with (DATA_DIR / "postgresql.conf").open("a", encoding="utf-8") as conf:
        conf.write(SERVER_SETTINGS)


def create_databases() -> None:
    url = f"postgresql://postgres@127.0.0.1:{PORT}/postgres"
    with psycopg.connect(url, autocommit=True) as conn:
        existing = {row[0] for row in conn.execute("SELECT datname FROM pg_database")}
        for name in DATABASES:
            if name not in existing:
                conn.execute(
                    psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name))
                )


def start() -> None:
    if not (DATA_DIR / "PG_VERSION").exists():
        create_cluster()
    if not is_running():
        result = run(binary("pg_ctl"), "start", "-w", "-D", str(DATA_DIR), "-l", str(LOG_FILE))
        if result.returncode != 0:
            sys.exit(f"Postgres did not start. See {LOG_FILE}")
    create_databases()
    print(f"Postgres is running on 127.0.0.1:{PORT} with databases {', '.join(DATABASES)}")


def stop() -> None:
    if is_running():
        run(binary("pg_ctl"), "stop", "-w", "-m", "fast", "-D", str(DATA_DIR))
    print("Postgres is stopped")


def status() -> None:
    print(f"Postgres is {'running' if is_running() else 'stopped'} (port {PORT})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("action", choices=["start", "stop", "status"])
    {"start": start, "stop": stop, "status": status}[parser.parse_args().action]()
