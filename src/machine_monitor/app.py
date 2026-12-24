"""The web service."""

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from machine_monitor import api
from machine_monitor.body_limit import BodyLimit
from machine_monitor.database import make_engine
from machine_monitor.quiet import watch_for_silence
from machine_monitor.settings import Settings

NAME = re.compile(r"[a-z0-9-]+")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)
    request_arrived = asyncio.Event()

    async def note_request() -> None:
        """Only the API changes what the watcher looks at, so only the API wakes it."""
        request_arrived.set()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        quiet_after = timedelta(minutes=settings.quiet_after_minutes)
        watcher = asyncio.create_task(watch_for_silence(engine, quiet_after, request_arrived))
        yield
        watcher.cancel()
        engine.dispose()

    app = FastAPI(title="Machine monitor", lifespan=lifespan)
    app.state.engine = engine
    app.state.settings = settings
    app.add_middleware(BodyLimit, max_bytes=1_000_000)
    app.include_router(api.router, dependencies=[Depends(note_request)])

    @app.get("/demo/{name}.json", include_in_schema=False)
    def demo_readings(name: str) -> FileResponse:
        """Compressed when the image is built, so the small server never has to."""
        path = settings.demo_folder / f"{name}.json.gz"
        if not NAME.fullmatch(name) or not path.is_file():
            raise HTTPException(404)
        headers = {"Content-Encoding": "gzip", "Cache-Control": "public, max-age=3600"}
        return FileResponse(path, media_type="application/json", headers=headers)

    @app.exception_handler(RequestValidationError)
    def refuse(_: Request, error: RequestValidationError) -> JSONResponse:
        """Say what is wrong and where. The default reply repeats the whole batch back."""
        problems = [{key: e[key] for key in ("loc", "msg")} for e in error.errors()[:10]]
        return JSONResponse({"detail": problems}, status_code=422)

    @app.get("/healthz", tags=["health"])
    def healthz() -> dict[str, str]:
        """Is the process up? It leaves the database alone, so host checks don't keep it awake."""
        return {"status": "ok"}

    @app.get("/readyz", tags=["health"])
    def readyz(request: Request) -> dict[str, str]:
        """Can the service do its job? It needs the database, with the migrations applied."""
        try:
            with request.app.state.engine.connect() as conn:
                version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        except SQLAlchemyError as error:
            raise HTTPException(503, "The database is not ready") from error
        return {"status": "ok", "schema": version}

    if settings.web_folder.is_dir():
        app.mount("/", StaticFiles(directory=settings.web_folder, html=True))
    return app
