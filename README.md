# Machine monitor

Devices send sensor readings. This service checks them, spots a machine that is starting to
fail, opens an alert with the reasons, and keeps a history of who did what about it.

**Status:** being built, one step at a time. So far there is a skeleton: the web service with
health checks, a Postgres database with migrations, tests, linting, a Docker image and CI.
There are no results yet. When there are, each number here will come from a script in this
repository that you can run again.

## Run it

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and everything else.

```sh
uv sync                                    # Python 3.12 and the packages
uv run python scripts/local_db.py start    # Windows: a real Postgres 18, no Docker needed
docker compose up -d db                    # Mac or Linux: the same thing with Docker
uv run alembic upgrade head                # create the tables
uv run uvicorn machine_monitor.app:create_app --factory
```

Then open http://127.0.0.1:8000/docs.

```sh
uv run pytest                              # tests, on a real Postgres
uv run ruff check . && uv run mypy         # linter and types
uv run python scripts/smoke_test.py http://127.0.0.1:8000
```

## Data

MetroPT-3: readings from the air compressor of a metro train, February to August 2020,
with four reported air leaks. This fetches it (218 MB) and checks that it arrived whole:

```sh
uv run python scripts/download_data.py
```

Davari, N., Veloso, B., Ribeiro, R. and Gama, J. (2021). MetroPT-3 Dataset. UCI Machine
Learning Repository. https://doi.org/10.24432/C5VW3R. Licence: CC BY 4.0. The data is not in
this repository.
