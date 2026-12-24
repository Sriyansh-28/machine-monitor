"""What runs on the device: keep every batch on disk until the service has confirmed it.

It uses only the standard library, so it can be copied onto a small machine by itself.

    client = DeviceClient("https://...", key, Path("outbox"))
    client.save(readings)   # always works, online or not
    client.flush()          # sends what is waiting, oldest first

Sending a batch twice is harmless, so after a timeout it is simply sent again. That also covers
the free server being asleep: the batch waits until the server is awake.
"""

import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Long enough for a sleeping server to wake up.
TIMEOUT_SECONDS = 90
LONGEST_WAIT_SECONDS = 300
# The server will never accept these, so sending them again is pointless.
HOPELESS = {400, 413, 422}

Post = Callable[[str, bytes, str], int]


class KeyRefused(Exception):
    """The key is wrong. Someone has to fix it. The batches stay on disk."""


def post(url: str, body: bytes, key: str) -> int:
    request = urllib.request.Request(  # noqa: S310 (the address comes from our own settings)
        url,
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return int(response.status)
    except urllib.error.HTTPError as error:
        return error.code


def sync_folder(folder: Path) -> None:
    """Make a new file name survive a power cut. Windows has no such call for folders."""
    if sys.platform != "win32":
        handle = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)


class DeviceClient:
    def __init__(self, url: str, key: str, folder: Path, post: Post = post) -> None:
        self.url = url.rstrip("/") + "/v1/readings"
        self.key = key
        self.outbox = folder
        self.refused = folder / "refused"
        self.refused.mkdir(parents=True, exist_ok=True)
        self.post = post
        self.failures = 0
        self.last_number = 0

    def save(self, readings: list[dict[str, Any]]) -> None:
        """Write a batch to disk. The rename makes it all or nothing, even in a power cut."""
        name = f"{self._next_number():020d}.json"
        unfinished = self.outbox / f"{name}.part"
        with unfinished.open("w", encoding="utf-8") as file:
            json.dump({"readings": readings}, file)
            file.flush()
            os.fsync(file.fileno())
        unfinished.replace(self.outbox / name)
        sync_folder(self.outbox)

    def _next_number(self) -> int:
        """Always higher than the last one, even if the clock stands still or is set back."""
        last = max([self.last_number, *(int(batch.stem) for batch in self.waiting())])
        self.last_number = max(time.time_ns(), last + 1)
        return self.last_number

    def waiting(self) -> list[Path]:
        return sorted(self.outbox.glob("*.json"))

    def flush(self) -> bool:
        """Send everything that is waiting. False means: stop now and try again later."""
        for batch in self.waiting():
            try:
                status = self.post(self.url, batch.read_bytes(), self.key)
            except OSError:  # no network, a timeout, or the server went away
                status = 0
            if status in (401, 403):
                raise KeyRefused(f"The service answered {status}")
            if status in HOPELESS:
                # Set it aside for a person to look at, or it would block the queue forever.
                batch.replace(self.refused / batch.name)
            elif 200 <= status < 300:
                batch.unlink()
            else:
                self.failures += 1
                return False
            self.failures = 0
        return True

    def seconds_to_wait(self) -> float:
        """Double the wait after each failure. The random part keeps devices from all returning
        in the same second after an outage."""
        longest = min(LONGEST_WAIT_SECONDS, 2.0**self.failures)
        return random.uniform(longest / 2, longest)  # noqa: S311 (not a secret)
