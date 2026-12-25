"""50 simulated devices, all sending at once as fast as the service answers.

    uv run python scripts/load_test.py http://127.0.0.1:8000

Each device sends 10 minutes of real readings per request, the way a device that was offline
catches up. Afterwards it checks that every reading was stored exactly once. Writes
results/load_test.json, including the hardware, because the numbers mean nothing without it.
"""

import argparse
import json
import os
import platform
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx2 as httpx
import psutil

from smoke_test import to_readings

RESULTS = Path(__file__).resolve().parent.parent / "results" / "load_test.json"
PER_REQUEST = 60


class SimulatedDevice(threading.Thread):
    def __init__(self, base: str, readings: list[dict[str, Any]], start: threading.Barrier) -> None:
        super().__init__()
        self.client = httpx.Client(base_url=base, timeout=60)
        demo = self.client.post("/v1/demo").raise_for_status().json()
        self.headers = {"Authorization": f"Bearer {demo['device_key']}"}
        self.readings = readings
        self.barrier = start
        self.stop_at = 0.0
        self.seconds: list[float] = []
        self.sent = self.stored = self.errors = 0

    def send(self, batch: list[dict[str, Any]]) -> dict[str, Any] | None:
        reply = self.client.post("/v1/readings", json={"readings": batch}, headers=self.headers)
        return reply.json() if reply.status_code == 200 else None

    def run(self) -> None:
        self.barrier.wait()
        for start in range(0, len(self.readings), PER_REQUEST):
            if time.monotonic() > self.stop_at:
                return
            batch = self.readings[start : start + PER_REQUEST]
            began = time.monotonic()
            receipt = self.send(batch)
            self.seconds.append(time.monotonic() - began)
            if receipt is None:
                self.errors += 1
                continue
            self.sent += len(batch)
            self.stored += receipt["stored"]


def hardware() -> dict[str, Any]:
    return {
        "cpu": processor_name(),
        "logical_cpus": os.cpu_count(),
        "memory_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "system": f"{platform.system()} {platform.release()}",
    }


def processor_name() -> str:
    if sys.platform == "win32":
        import winreg

        path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    cpuinfo = Path("/proc/cpuinfo")
    lines = cpuinfo.read_text().splitlines() if cpuinfo.exists() else []
    names = [line.partition(":")[2].strip() for line in lines if line.startswith("model name")]
    return names[0] if names else platform.machine()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("url")
    parser.add_argument("--devices", type=int, default=50)
    parser.add_argument("--seconds", type=int, default=40)
    parser.add_argument("--where", default="Service, Postgres and the 50 devices on one laptop")
    args = parser.parse_args()

    part = httpx.get(f"{args.url}/demo/failure-3.json", timeout=90).raise_for_status().json()
    readings = to_readings(part)
    barrier = threading.Barrier(args.devices + 1)
    devices = [SimulatedDevice(args.url, readings, barrier) for _ in range(args.devices)]
    for device in devices:
        device.start()
    began = time.monotonic()
    for device in devices:
        device.stop_at = began + args.seconds
    barrier.wait()
    for device in devices:
        device.join()
    took = time.monotonic() - began

    # Send the last confirmed batch of every device again. Nothing may be stored twice.
    repeated = 0
    for device in devices:
        receipt = device.send(device.readings[max(0, device.sent - PER_REQUEST) : device.sent])
        repeated += receipt["stored"] if receipt else 0

    seconds = sorted(second for device in devices for second in device.seconds)
    cuts = statistics.quantiles(seconds, n=100)
    stored = sum(device.stored for device in devices)
    result = {
        "where": args.where,
        "hardware": hardware(),
        "devices": args.devices,
        "readings_per_request": PER_REQUEST,
        "seconds": round(took, 1),
        "requests": len(seconds),
        "errors": sum(device.errors for device in devices),
        "readings_confirmed": sum(device.sent for device in devices),
        "readings_stored": stored,
        "readings_stored_twice": repeated,
        "readings_per_second": round(stored / took),
        "latency_ms": {
            "median": round(1000 * cuts[49]),
            "p95": round(1000 * cuts[94]),
            "p99": round(1000 * cuts[98]),
        },
    }
    RESULTS.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
