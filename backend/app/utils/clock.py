from datetime import UTC, datetime


def as_utc(value: datetime) -> datetime:
    """SQLite gives times without a zone, and PostgreSQL in the zone of the server."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
