"""The database tables, described once, and how to connect to them."""

from sqlalchemy import (
    Column,
    DateTime,
    Engine,
    Identity,
    Integer,
    MetaData,
    Table,
    Text,
    create_engine,
    func,
)

metadata = MetaData(
    naming_convention={
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    }
)

devices = Table(
    "devices",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("name", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)


def make_engine(database_url: str) -> Engine:
    return create_engine(
        database_url,
        pool_size=5,
        max_overflow=5,
        # The free database suspends itself after a few idle minutes and drops its
        # connections, so check each one before using it.
        pool_pre_ping=True,
        connect_args={"connect_timeout": 15},
    )
