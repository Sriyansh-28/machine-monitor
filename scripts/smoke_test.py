"""Check a running copy of the service from the outside, the way a visitor would reach it.

    uv run python scripts/smoke_test.py http://127.0.0.1:8000

It uses only the standard library, so it runs anywhere. The free host puts an idle service to
sleep and takes about a minute to wake it, so the first check is patient.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

WAKE_UP_SECONDS = 150


class Failed(Exception):
    pass


def get(url: str, timeout: float = 30) -> Any:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise Failed(f"GET {url} answered {error.code}: {error.read()[:200]!r}") from error


def wait_until_awake(base: str) -> None:
    deadline = time.monotonic() + WAKE_UP_SECONDS
    while True:
        try:
            if get(f"{base}/healthz")["status"] == "ok":
                return
        except (Failed, OSError, ValueError) as error:
            if time.monotonic() > deadline:
                raise Failed(f"Not awake after {WAKE_UP_SECONDS} seconds: {error}") from error
        time.sleep(1)


def database_is_ready(base: str) -> None:
    if get(f"{base}/readyz")["status"] != "ok":
        raise Failed("/readyz did not answer ok")


CHECKS = {
    "the service is awake": wait_until_awake,
    "the database is ready": database_is_ready,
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
