"""The four failures the train operator reported, copied from the dataset page."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Failure:
    number: int
    start: str
    end: str


FAILURES = (
    Failure(1, "2020-04-18 00:00", "2020-04-18 23:59"),
    Failure(2, "2020-05-29 23:30", "2020-05-30 06:00"),
    Failure(3, "2020-06-05 10:00", "2020-06-07 14:30"),
    Failure(4, "2020-07-15 14:30", "2020-07-15 19:00"),
)
