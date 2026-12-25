"""Replay a real week, including failure 4, the way a bad connection would deliver it."""

import random
from typing import Any

import pytest
from conftest import AddDevice, state_of
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_ingest import send

from training.dataset import Readings

WEEK = ("2020-07-12", "2020-07-19")
PER_BATCH = 500

Rows = list[dict[str, Any]]


def in_batches(rows: Rows) -> list[Rows]:
    return [rows[i : i + PER_BATCH] for i in range(0, len(rows), PER_BATCH)]


def bad_connection(rows: Rows, rng: random.Random) -> list[Rows]:
    """Shuffle, repeat and overlap. Nothing is lost here: the drops happen before this."""
    strays = set(rng.sample(range(len(rows)), len(rows) // 100))  # 1% turn up in any batch
    batches = in_batches([row for i, row in enumerate(rows) if i not in strays])
    for i in strays:
        rng.choice(batches).insert(0, rows[i])
    batches += rng.sample(batches, len(batches) // 5)  # a fifth of the batches come twice
    batches = [batch + rng.sample(rng.choice(batches), 20) for batch in batches]  # overlaps
    for batch in batches:
        rng.shuffle(batch)
    rng.shuffle(batches)
    return batches


@pytest.fixture(scope="module")
def week(dataset: Readings) -> Rows:
    """A real week with 3% of its readings dropped at random."""
    rng = random.Random(7)
    return [row for row in dataset.between(*WEEK).as_json() if rng.random() > 0.03]


def test_a_messy_week_ends_in_exactly_the_same_state_as_a_clean_one(
    client: TestClient, engine: Engine, add_device: AddDevice, week: Rows
) -> None:
    clean, messy = add_device("clean"), add_device("messy")
    for batch in in_batches(week):
        send(client, clean.key, batch)
    for batch in bad_connection(week, random.Random(11)):
        send(client, messy.key, batch)
    expected, actual = state_of(engine, clean.id), state_of(engine, messy.id)
    assert len(expected["readings"]) == len(week) > 40_000
    for table, rows in expected.items():
        assert actual[table] == rows, f"{table} differs"
