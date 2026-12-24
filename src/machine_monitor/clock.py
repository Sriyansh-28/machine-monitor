"""Minutes since 1970, and back."""

from datetime import UTC, datetime


def to_minute(moment: datetime) -> int:
    return int(moment.timestamp()) // 60


def to_moment(minute: int) -> datetime:
    return datetime.fromtimestamp(minute * 60, UTC)
