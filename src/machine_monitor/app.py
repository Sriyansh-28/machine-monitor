"""The web service."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from machine_monitor.database import make_engine
from machine_monitor.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="Machine monitor", lifespan=lifespan)
    app.state.engine = engine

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
