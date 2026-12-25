"""The HTTP interface."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from machine_monitor.database import devices
from machine_monitor.ingest import Batch, Receipt, store_batch
from machine_monitor.keys import hash_key

router = APIRouter(prefix="/v1")
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def sending_device(request: Request, credentials: Credentials) -> int:
    """The device is whichever one the key belongs to. A request can't name another."""
    if credentials:
        wanted = hash_key(request.app.state.settings.secret_key, credentials.credentials)
        with request.app.state.engine.connect() as conn:
            found = conn.execute(select(devices.c.id).where(devices.c.key_hash == wanted)).scalar()
        if found is not None:
            return int(found)
    raise HTTPException(401, "Unknown device key", headers={"WWW-Authenticate": "Bearer"})


@router.post("/readings", tags=["devices"])
def send_readings(
    request: Request, batch: Batch, device_id: Annotated[int, Depends(sending_device)]
) -> Receipt:
    """Store a batch of readings. Sending the same batch again is always safe."""
    with request.app.state.engine.begin() as conn:
        return store_batch(conn, device_id, batch, datetime.now(UTC))
