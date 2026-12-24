"""Keys for devices and for the people who watch them.

The database keeps only a keyed hash, so a leaked copy of it opens nothing.
"""

import hashlib
import hmac
import secrets

from pydantic import SecretStr
from sqlalchemy import Connection, insert

from machine_monitor.database import devices, operators


def hash_key(secret: SecretStr, key: str) -> bytes:
    """A fast hash is right here: keys are 256 random bits, so there is nothing to guess."""
    return hmac.new(secret.get_secret_value().encode(), key.encode(), hashlib.sha256).digest()


def new_key() -> str:
    return "mm_" + secrets.token_urlsafe(32)


def add_device(conn: Connection, secret: SecretStr, name: str) -> tuple[int, str]:
    """Returns the new device's number and its key. The key can't be read back later."""
    key = new_key()
    query = insert(devices).values(name=name, key_hash=hash_key(secret, key))
    return conn.execute(query.returning(devices.c.id)).scalar_one(), key


def add_operator(
    conn: Connection, secret: SecretStr, name: str, device_id: int | None = None
) -> str:
    """Returns the person's key. Without a device, they can see and act on every device."""
    key = new_key()
    row = {"name": name, "key_hash": hash_key(secret, key), "device_id": device_id}
    conn.execute(insert(operators).values(row))
    return key
