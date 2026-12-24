"""Check a running copy of the service from the outside, the way a visitor would reach it.

    uv run python scripts/smoke_test.py http://127.0.0.1:8000

It uses only the standard library, so it runs anywhere. The free host puts an idle service to
sleep and takes about a minute to wake it, so the first check is patient.
"""

import argparse
import gzip
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from itertools import accumulate
from pathlib import Path
from typing import Any

WAKE_UP_SECONDS = 150
SCORE = Path(__file__).resolve().parent.parent / "results" / "score.json"
FAILURE = 3


class Failed(Exception):
    pass


def call(url: str, key: str = "", body: Any = None, timeout: float = 60) -> Any:
    request = urllib.request.Request(  # noqa: S310 (the person running this chose the address)
        url,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            content = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                content = gzip.decompress(content)
            return json.loads(content)
    except urllib.error.HTTPError as error:
        raise Failed(f"{url} answered {error.code}: {error.read()[:200]!r}") from error


def to_readings(part: dict[str, Any]) -> list[dict[str, Any]]:
    """Undo the compact form that training/demo.py writes."""
    readings: list[dict[str, Any]] = []
    for moment, row in zip(
        accumulate(part["steps"]), zip(*part["values"], strict=True), strict=True
    ):
        second = part["first"] + moment
        readings.append({"ts": datetime.fromtimestamp(second, UTC).isoformat()})
        for index, (name, value) in enumerate(zip(part["signals"], row, strict=True)):
            readings[-1][name] = value / part["scale"] if index < 7 else int(value > 0)
    return readings


def wait_until_awake(base: str) -> None:
    deadline = time.monotonic() + WAKE_UP_SECONDS
    while True:
        try:
            if call(f"{base}/healthz")["status"] == "ok":
                return
        except (Failed, OSError, ValueError) as error:
            if time.monotonic() > deadline:
                raise Failed(f"Not awake after {WAKE_UP_SECONDS} seconds: {error}") from error
        time.sleep(1)


def database_is_ready(base: str) -> None:
    if call(f"{base}/readyz")["status"] != "ok":
        raise Failed("/readyz did not answer ok")


def the_page_loads(base: str) -> None:
    with urllib.request.urlopen(f"{base}/", timeout=60) as response:  # noqa: S310
        if b"<title>Machine monitor</title>" not in response.read():
            raise Failed("The web page is missing")


def a_failure_opens_the_right_alert(base: str) -> None:
    """Do what a visitor does: replay three days, see one alert, acknowledge it."""
    expected = json.loads(SCORE.read_text(encoding="utf-8"))["rule"]["failures"][FAILURE - 1]
    demo = call(f"{base}/v1/demo", body={})
    readings = to_readings(call(f"{base}/demo/failure-{FAILURE}.json"))
    for start in range(0, len(readings), 500):
        batch = {"readings": readings[start : start + 500]}
        call(f"{base}/v1/readings", demo["device_key"], batch)
    alerts = call(f"{base}/v1/alerts", demo["operator_key"])
    opened = [alert["opened_at"].replace("T", " ")[:16] for alert in alerts]
    if opened != [expected["opened_at"]]:
        raise Failed(f"Alerts opened at {opened}, not only at {expected['opened_at']}")
    url = f"{base}/v1/alerts/{alerts[0]['id']}/acknowledge"
    if call(url, demo["operator_key"], {"note": "Smoke test"})["status"] != "acknowledged":
        raise Failed("The alert could not be acknowledged")


def a_wrong_key_is_refused(base: str) -> None:
    try:
        call(f"{base}/v1/alerts", "wrong")
    except Failed as error:
        if "answered 401" in str(error):
            return
        raise
    raise Failed("A wrong key was accepted")


CHECKS = {
    "the service is awake": wait_until_awake,
    "the database is ready": database_is_ready,
    "the page loads": the_page_loads,
    "a wrong key is refused": a_wrong_key_is_refused,
    "a replayed failure opens the right alert": a_failure_opens_the_right_alert,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("url", help="address of the service, for example http://127.0.0.1:8000")
    base = parser.parse_args().url.rstrip("/")
    for name, check in CHECKS.items():
        started = time.monotonic()
        try:
            check(base)
        except (Failed, OSError, KeyError, ValueError) as error:
            sys.exit(f"FAIL  {name}: {error}")
        print(f"ok    {name} ({time.monotonic() - started:.1f} s)")


if __name__ == "__main__":
    main()
