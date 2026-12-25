"""The live service and the training script must see the same numbers."""

from datetime import timedelta

import numpy as np
from conftest import AddDevice
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from test_ingest import NOON, batch, send
from test_replay import PER_BATCH, WEEK

from machine_monitor.alerting import find_episodes
from machine_monitor.clock import to_minute
from machine_monitor.database import alerts, minutes
from machine_monitor.features import FEATURES, WINDOW_MINUTES
from training.dataset import Readings, to_seconds
from training.score import SHIPPED, Detector
from training.train import build_features


def live(engine: Engine, device_id: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    query = select(minutes).where(minutes.c.device_id == device_id).order_by(minutes.c.minute)
    with engine.connect() as conn:
        rows = conn.execute(query).all()
    empty = [np.nan] * len(FEATURES)
    return (
        np.array([int(row.minute.timestamp()) // 60 for row in rows]),
        np.array([row.features or empty for row in rows]),
        np.array([np.nan if row.score is None else row.score for row in rows]),
    )


def test_a_week_through_the_api_gives_the_features_the_training_script_gets(
    client: TestClient, engine: Engine, add_device: AddDevice, dataset: Readings
) -> None:
    week = dataset.between(*WEEK)
    device = add_device("compressor")
    rows = week.as_json()
    for start in range(0, len(rows), PER_BATCH):
        send(client, device.key, rows[start : start + PER_BATCH])
    minute, features, scores = live(engine, device.id)

    expected_minute, expected = build_features(week)
    # The last minute is not over yet, as far as the service can know.
    assert np.array_equal(minute, expected_minute)
    assert np.array_equal(features[:-1], expected[:-1], equal_nan=True)
    assert np.isnan(features[-1]).all()
    assert np.sum(~np.isnan(scores)) > 6000
    assert np.array_equal(scores, Detector.load(SHIPPED).score(features), equal_nan=True)

    # And the alerts are the ones that the offline score counts.
    detector = Detector.load(SHIPPED)
    offline = find_episodes(expected_minute[:-1], detector.score(expected[:-1]), detector.limits)
    with engine.connect() as conn:
        rows = conn.execute(select(alerts).order_by(alerts.c.opened_at)).all()
    opened = [to_minute(row.opened_at) for row in rows if not row.withdrawn]
    assert opened == [episode.opened_at for episode in offline]
    assert len(opened) >= 2  # failure 4 and the false alarm of 17 July

    # Training runs on the whole file. Four hours in, that makes no difference any more.
    all_minutes, all_features = build_features(dataset)
    settled = minute[(minute >= to_seconds(WEEK[0]) // 60 + WINDOW_MINUTES)][:-1]
    from_file = all_features[np.searchsorted(all_minutes, settled)]
    from_api = features[np.searchsorted(minute, settled)]
    assert np.array_equal(from_api, from_file, equal_nan=True)


def test_a_minute_is_scored_only_when_it_is_over(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    device = add_device("one")
    rows = batch(3 * 360)
    send(client, device.key, rows[:500])
    send(client, device.key, rows[500:-3])
    assert np.isnan(live(engine, device.id)[2][-1])
    send(client, device.key, rows[-3:])
    assert np.isnan(live(engine, device.id)[2][-1])
    send(client, device.key, batch(1, start=NOON + timedelta(hours=3)))
    assert not np.isnan(live(engine, device.id)[2][-2])


def test_a_late_reading_corrects_every_minute_that_should_have_seen_it(
    client: TestClient, engine: Engine, add_device: AddDevice
) -> None:
    clean, late = add_device("clean"), add_device("late")
    rows = batch(5 * 360)
    for start in range(0, len(rows), 900):
        send(client, clean.key, rows[start : start + 900])
    missing = 700
    without = rows[:missing] + rows[missing + 1 :]
    for start in range(0, len(without), 900):
        send(client, late.key, without[start : start + 900])
    before = live(engine, late.id)[1]
    send(client, late.key, [rows[missing]])
    after, expected = live(engine, late.id)[1], live(engine, clean.id)[1]
    assert not np.array_equal(before, expected, equal_nan=True)
    assert np.array_equal(after, expected, equal_nan=True)
