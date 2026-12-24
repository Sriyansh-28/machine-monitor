"""The HTTP interface."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import Column, ColumnElement, Connection, Row, Table, func, select, true

from machine_monitor.alert_book import NotAllowed, act
from machine_monitor.database import alert_events, alerts, devices, minutes, operators
from machine_monitor.demo import create_demo
from machine_monitor.evaluate import shipped_detector
from machine_monitor.ingest import Batch, QuotaUsed, Receipt, store_batch
from machine_monitor.keys import hash_key

router = APIRouter(prefix="/v1")
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def look_up(request: Request, credentials: Credentials, table: Table) -> Row[Any]:
    if credentials:
        wanted = hash_key(request.app.state.settings.secret_key, credentials.credentials)
        with request.app.state.engine.connect() as conn:
            row = conn.execute(select(table).where(table.c.key_hash == wanted)).first()
        if row:
            return row
    raise HTTPException(401, "Unknown key", headers={"WWW-Authenticate": "Bearer"})


def sending_device(request: Request, credentials: Credentials) -> int:
    """The device is whichever one the key belongs to. A request can't name another."""
    return int(look_up(request, credentials, devices).id)


def current_operator(request: Request, credentials: Credentials) -> Row[Any]:
    return look_up(request, credentials, operators)


Operator = Annotated[Row[Any], Depends(current_operator)]


@router.post("/readings", tags=["devices"])
def send_readings(
    request: Request, batch: Batch, device_id: Annotated[int, Depends(sending_device)]
) -> Receipt:
    """Store a batch of readings. Sending the same batch again is always safe."""
    try:
        with request.app.state.engine.begin() as conn:
            return store_batch(conn, device_id, batch, datetime.now(UTC))
    except QuotaUsed as error:
        raise HTTPException(403, "This demo device has stored all it may") from error


class Demo(BaseModel):
    device_id: int
    device_key: str
    operator_key: str
    expires_at: datetime


@router.post("/demo", tags=["demo"], status_code=201)
def start_demo(request: Request) -> Demo:
    """A private device for one visitor, and a key to watch it. Both disappear after two hours."""
    settings = request.app.state.settings
    with request.app.state.engine.begin() as conn:
        demo = create_demo(conn, settings.secret_key, settings.max_demo_devices, datetime.now(UTC))
    if demo is None:
        raise HTTPException(503, "Too many demos are running. Please try again in a while")
    return Demo(**demo)


class Event(BaseModel):
    at: datetime
    actor: str
    action: str
    note: str


class Alert(BaseModel):
    id: int
    device_id: int
    cause: Literal["failing", "quiet"]
    status: Literal["open", "acknowledged", "resolved"]
    opened_at: datetime
    ended_at: datetime | None
    created_at: datetime
    withdrawn: bool
    detector: str | None
    details: dict[str, Any]
    history: list[Event]


class DeviceStatus(BaseModel):
    id: int
    name: str
    status: Literal["ok", "failing", "quiet", "not enough data"]
    last_seen_at: datetime | None
    last_reading_at: datetime | None


class Minute(BaseModel):
    minute: datetime
    score: float | None  # empty: not enough data to say


class Chart(BaseModel):
    opens_above: float
    closes_below: float
    minutes: list[Minute]


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=500)


def visible(operator: Row[Any], column: Column[int]) -> ColumnElement[bool]:
    """Someone who may only see one device can't find out that others exist."""
    return true() if operator.device_id is None else column == operator.device_id


def read_alerts(conn: Connection, *conditions: ColumnElement[bool]) -> list[Alert]:
    query = select(alerts).where(*conditions).order_by(alerts.c.opened_at.desc()).limit(100)
    rows = conn.execute(query).all()
    history: dict[int, list[Event]] = {row.id: [] for row in rows}
    events = select(alert_events).where(alert_events.c.alert_id.in_(history))
    for event in conn.execute(events.order_by(alert_events.c.id)):
        history[event.alert_id].append(Event.model_validate(event, from_attributes=True))
    return [Alert(**row._mapping, history=history[row.id]) for row in rows]


@router.get("/devices", tags=["operators"])
def list_devices(request: Request, operator: Operator) -> list[DeviceStatus]:
    latest_score = (
        select(minutes.c.score)
        .where(minutes.c.device_id == devices.c.id, minutes.c.bad_in_a_row.is_not(None))
        .order_by(minutes.c.minute.desc())
        .limit(1)
        .scalar_subquery()
    )
    unresolved = (
        select(func.array_agg(alerts.c.cause))
        .where(alerts.c.device_id == devices.c.id, alerts.c.status != "resolved")
        .scalar_subquery()
    )
    query = select(devices, latest_score.label("score"), unresolved.label("causes"))
    query = query.where(visible(operator, devices.c.id)).order_by(devices.c.id)
    result = []
    with request.app.state.engine.connect() as conn:
        for row in conn.execute(query):
            causes = row.causes or []
            # Silence comes first: whatever we knew about the machine is out of date.
            status = next((c for c in ("quiet", "failing") if c in causes), None)
            status = status or ("ok" if row.score is not None else "not enough data")
            result.append(DeviceStatus(**{**row._mapping, "status": status}))
    return result


@router.get("/devices/{device_id}/scores", tags=["operators"])
def scores(
    request: Request, operator: Operator, device_id: int, after: AwareDatetime | None = None
) -> Chart:
    """The score of each minute, oldest first, for the last week or since a given minute."""
    conditions = [minutes.c.device_id == device_id, visible(operator, minutes.c.device_id)]
    conditions.append(minutes.c.bad_in_a_row.is_not(None))
    if after:
        conditions.append(minutes.c.minute > after)
    query = select(minutes.c.minute, minutes.c.score).where(*conditions)
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(query.order_by(minutes.c.minute.desc()).limit(7 * 24 * 60)).all()
    limits = shipped_detector().limits
    return Chart(
        opens_above=limits.open_above,
        closes_below=limits.close_below,
        minutes=[Minute(minute=row.minute, score=row.score) for row in reversed(rows)],
    )


@router.get("/alerts", tags=["operators"])
def list_alerts(request: Request, operator: Operator) -> list[Alert]:
    """The newest 100 alerts, each with its history. Withdrawn ones are left out."""
    with request.app.state.engine.connect() as conn:
        return read_alerts(conn, visible(operator, alerts.c.device_id), ~alerts.c.withdrawn)


@router.post("/alerts/{alert_id}/{action}", tags=["operators"])
def act_on_alert(
    request: Request,
    operator: Operator,
    alert_id: int,
    action: Literal["acknowledge", "resolve"],
    note: Note,
) -> Alert:
    """Acknowledge or resolve an alert. The history records who did it and when."""
    mine = (alerts.c.id == alert_id, visible(operator, alerts.c.device_id))
    with request.app.state.engine.begin() as conn:
        if conn.execute(select(alerts.c.id).where(*mine)).first() is None:
            raise HTTPException(404, "There is no such alert")
        try:
            act(conn, alert_id, action, operator.name, note.note)
        except NotAllowed as error:
            raise HTTPException(409, str(error)) from error
        return read_alerts(conn, *mine)[0]
