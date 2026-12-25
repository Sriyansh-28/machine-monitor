"""Write the numbers in the README from the files in results/, so nobody has to type them.

    uv run python -m scripts.readme_numbers

A test fails if the README and the results ever disagree.
"""

import json
import re
from pathlib import Path
from typing import Any

from training.score import lead

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"


def load(name: str) -> dict[str, Any]:
    content: dict[str, Any] = json.loads((ROOT / "results" / f"{name}.json").read_text("utf-8"))
    return content


def score_table() -> str:
    found = load("score")
    rule, model = found["rule"], found["model"]
    rows = [
        f"| {a['failure']} | {a['reported_start']} | {lead(a)} | {lead(b)} |"
        for a, b in zip(rule["failures"], model["failures"], strict=True)
    ]
    return "\n".join(
        [
            "| Failure | Reported start | Rule's alert | Model's alert |",
            "|---|---|---|---|",
            *rows,
            f"| **Caught** | | {rule['caught']} of 4 | {model['caught']} of 4 |",
            f"| **False alarms** | in {rule['weeks_judged']} weeks | {rule['false_alarms']} "
            f"({rule['false_alarms_per_week']} a week) | {model['false_alarms']} "
            f"({model['false_alarms_per_week']} a week) |",
        ]
    )


def load_table() -> str:
    found = load("load_test")
    hardware, latency = found["hardware"], found["latency_ms"]
    return "\n".join(
        [
            "| | |",
            "|---|---|",
            f"| Hardware | {hardware['cpu']}, {hardware['logical_cpus']} logical CPUs, "
            f"{hardware['memory_gb']} GB, {hardware['system']} |",
            f"| Setup | {found['where']} |",
            f"| Requests | {found['requests']:,} in {found['seconds']:g} seconds, "
            f"{found['errors']} errors |",
            f"| Readings stored | {found['readings_stored']:,} of "
            f"{found['readings_confirmed']:,} confirmed, {found['readings_stored_twice']} twice |",
            f"| Throughput | {found['readings_per_second']:,} readings a second |",
            f"| Time per request | median {latency['median']:,} ms, 95th percentile "
            f"{latency['p95']:,} ms, 99th {latency['p99']:,} ms |",
        ]
    )


BLOCKS = {"score": score_table, "load": load_table}


def fill(text: str) -> str:
    for name, build in BLOCKS.items():
        start, end = f"<!-- {name} -->", f"<!-- /{name} -->"
        pattern = re.compile(f"{re.escape(start)}.*?{re.escape(end)}", re.DOTALL)
        text, count = pattern.subn(f"{start}\n{build()}\n{end}".replace("\\", r"\\"), text)
        if count != 1:
            raise SystemExit(f"The README needs exactly one {start} block")
    return text


if __name__ == "__main__":
    README.write_text(fill(README.read_text("utf-8")), "utf-8", newline="\n")
    print("The README matches results/")
