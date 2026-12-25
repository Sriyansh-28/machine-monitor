# Machine monitor

Sensors on a machine send readings. This service stores them, notices when the machine starts to
fail, opens an alert that says why, and keeps a record of who did what about it.

The model is the small part. Most of the work went into what usually breaks around one: devices
that go offline and send late, data that arrives twice, features that differ between training and
live use, and alerts nobody trusts.

**[Try it live](https://machine-monitor-teal.vercel.app)**: press "Replay a failure" and acknowledge the
alert. The service stops when nobody is visiting, so the first page can take a moment.

![Three days of readings around a real failure, with the alert](docs/img/demo.jpg)

The page replays three days of real readings around a failure in about a minute. Your browser plays
the device, with its own key, through the public API. Unplug it halfway and see what happens.

## Results

MetroPT-3 has seven months of readings from the air compressor of a metro train, with four reported
air leaks. I compared a one-line rule (how much of the last four hours was the compressor under
load?) with a multivariate model. Both use the same data, windows and alert logic. The table says
when each alert opened, compared with the reported start.

<!-- score -->
| Failure | Reported start | Rule's alert | Model's alert |
|---|---|---|---|
| 1 | 2020-04-18 00:00 | 1 h 50 min after | 1 h 04 min after |
| 2 | 2020-05-29 23:30 | 1 h 06 min after | 0 h 27 min after |
| 3 | 2020-06-05 10:00 | 1 h 07 min after | 47 h 04 min before, but it closed again before the start |
| 4 | 2020-07-15 14:30 | 7 h 31 min before | 36 h 01 min before, but it closed again before the start |
| **Caught** | | 4 of 4 | 4 of 4 |
| **False alarms** | in 13.82 weeks | 8 (0.58 a week) | 12 (0.87 a week) |
<!-- /score -->

**The rule ships.** It caught as many failures and raised fewer false alarms, which was the
condition I wrote down [before scoring anything](docs/definitions.md).

Read the table with these in mind:

- Three of the rule's four alerts opened *after* the failure had begun. It notices a failure early
  on. It doesn't predict one.
- The model's two early alerts closed again before the failure started, so they may be luck.
- Four failures are far too few to say how either would do on another machine.
- Some "false" alarms look exactly like a failure in the data. Nobody reported one, so they count
  against us.

[All results, with every false alarm](docs/results.md) ·
[What is really in the dataset](docs/data-report.md), including where it disagrees with its own page

## How it works

```mermaid
flowchart LR
    device["Device<br/>keeps batches until confirmed"] -->|"readings, own key"| api["FastAPI"]
    api --> store["Store once per<br/>device and time"]
    store --> minute["Rebuild the minutes<br/>that changed"]
    minute --> score["Score the last 4 hours<br/>same code as training"]
    score --> alert["Open, correct or<br/>close the alert"]
    alert --> people["Operator<br/>acknowledges, resolves"]
    store & minute & alert --- db[("Postgres")]
```

All of that happens in one transaction per batch. A few decisions that matter:

- **Repeats do nothing.** The primary key is (device, time on the reading), so a device can send a
  batch again whenever it isn't sure.
- **Arrival order doesn't matter.** A minute is rebuilt from its stored readings, never added to.
  Values are stored as whole numbers, because floating point sums depend on their order.
- **One set of feature code.** [`features.py`](src/machine_monitor/features.py) runs in training
  and in the live service. There is no second version.
- **Late data can change the past.** An alert's start and end follow the readings. If late readings
  show it should never have opened, it is withdrawn and kept in the history.
- **No flicker.** It takes ten bad minutes in a row to open an alert, and a clearly lower score to
  close it.
- **Silence is an alert too.** No data is not the same as healthy.

## How I know it works

| Claim | Test |
|---|---|
| A real week with 3% of readings dropped, sent shuffled and with repeats, ends in exactly the same rows as a clean replay | [`test_replay.py`](tests/test_replay.py) |
| A week through the API gives exactly the training features, and the same alerts as the offline score | [`test_live_features.py`](tests/test_live_features.py) |
| One open alert per cause, a full history, and a wrong click can't hide a failing machine | [`test_alerts.py`](tests/test_alerts.py) |
| A lost reply, a restart or a bad batch loses nothing | [`test_device_client.py`](tests/test_device_client.py) |

Tests run on a real Postgres. CI also rebuilds every published result from the original dataset and
fails if a number changes, then starts the container with 512 MB and replays a failure through it.

### Load test

50 simulated devices, each sending as fast as the service answers:

<!-- load -->
| | |
|---|---|
| Hardware | Intel(R) Core(TM) i5-1035G1 CPU @ 1.00GHz, 8 logical CPUs, 7.8 GB, Windows 11 |
| Setup | Service, Postgres and the 50 devices on one laptop |
| Requests | 1,926 in 41 seconds, 0 errors |
| Readings stored | 115,560 of 115,560 confirmed, 0 twice |
| Throughput | 2,820 readings a second |
| Time per request | median 1,031 ms, 95th percentile 1,609 ms, 99th 1,949 ms |
<!-- /load -->

In normal use, 50 of these devices send 5 readings a second.

## Limits

- One compressor, four failures, all of them air leaks. Nothing here shows it works on others.
- The rule trusts one on/off signal. When that sensor misbehaves, it raises a false alarm. The
  20 April one is an example.
- It averages four hours, so it needs about an hour to notice even a sudden failure.
- Raw readings are kept for a week. A device that is offline for longer loses the oldest ones.
- The free host pauses the service between requests, and a paused service can't notice a silent
  device. That alert needs a host that keeps running.
- A real device that sends all day keeps the database awake, and Neon's free hours don't cover a
  whole month of that. The free setup is for the demo, not for watching a real machine.
- It has never run against a real machine.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Node 24. On Windows, a real Postgres comes with the
Python packages. On Mac or Linux, use Docker for the database.

```sh
uv sync
uv run python scripts/local_db.py start      # Mac or Linux: docker compose up -d db
uv run alembic upgrade head
uv run python -m training.download           # 218 MB, checked against a checksum
uv run python -m training.demo               # the readings that the page replays
npm --prefix web ci && npm --prefix web run build
uv run uvicorn machine_monitor.app:create_app --factory
```

Open http://127.0.0.1:8000, or http://127.0.0.1:8000/docs for the API.

To get every number on this page again:

```sh
uv run python -m training.check_data         # docs/data-report.md
uv run python -m training.train              # models/
uv run python -m training.score              # docs/results.md
uv run python scripts/load_test.py http://127.0.0.1:8000
uv run python -m scripts.readme_numbers           # copies them into this file
```

Tests and checks:

```sh
uv run pytest -n 2
uv run ruff check . && uv run mypy
npm --prefix web test
uv run python scripts/smoke_test.py http://127.0.0.1:8000
```

To add a real device: `uv run python -m machine_monitor.admin add-device "Compressor 7"` prints its
key, and [`device_client.py`](src/machine_monitor/device_client.py) runs on it with nothing but
Python.

## Deploy

It runs at https://machine-monitor-teal.vercel.app as one container on Vercel's free plan, with a free
Postgres on Neon. To check it, replay a failure through its public API:

```sh
uv run python scripts/smoke_test.py https://machine-monitor-teal.vercel.app
```

[`vercel.json`](vercel.json) tells Vercel to build the [`Dockerfile`](Dockerfile), and to deploy
only the `main` branch. It needs three variables: `DATABASE_URL`, `SECRET_KEY` and `PORT=8000`. The
service refuses to start in production without the first two.

Neon's free plan counts the hours the database is awake. So the service closes its connections when
no real device is being watched and nobody is visiting, and then the database can sleep.

## Data

Davari, N., Veloso, B., Ribeiro, R. and Gama, J. (2021). MetroPT-3 Dataset. UCI Machine Learning
Repository. https://doi.org/10.24432/C5VW3R. Licence:
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The data is not in this repository. The
demo shows three-day parts of it.
