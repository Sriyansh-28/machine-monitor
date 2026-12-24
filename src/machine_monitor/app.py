"""The web service."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from machine_monitor import api
from machine_monitor.body_limit import BodyLimit
from machine_monitor.database import make_engine
from machine_monitor.quiet import watch_for_silence
from machine_monitor.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        quiet_after = timedelta(minutes=settings.quiet_after_minutes)
        watcher = asyncio.create_task(watch_for_silence(engine, quiet_after))
        yield
        watcher.cancel()
        engine.dispose()

    app = FastAPI(title="Machine monitor", lifespan=lifespan)
    app.state.engine = engine
    app.state.settings = settings
    app.add_middleware(BodyLimit, max_bytes=1_000_000)
    app.include_router(api.router)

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

    return app
