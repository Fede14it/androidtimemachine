import hmac
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest
from sqlalchemy import func, select, text

from atm import __version__
from atm.api import auth, backups, companion, data, devices, files, restores, system, virtual
from atm.bootstrap import ensure_admin
from atm.config import get_settings
from atm.db import session_scope
from atm.events import get_redis
from atm.models import Backup, Device, Job, Repository

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    ensure_admin()
    yield


def create_app() -> FastAPI:
    docs = get_settings().docs_enabled
    app = FastAPI(
        title="Android Time Machine",
        version=__version__,
        lifespan=lifespan,
        # The dashboard serves the interactive page: FastAPI's own loads scripts from a CDN.
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    for module in (auth, devices, backups, files, data, restores, system, virtual, companion):
        app.include_router(module.router)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, str]:
        """Readiness for Docker and for the reverse proxy."""
        try:
            with session_scope() as db:
                db.execute(text("SELECT 1"))
            get_redis().ping()
        except Exception as exc:
            log.error("health check failed: %s", exc)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Dependency unavailable") from exc
        return {"status": "ok", "version": __version__}

    @app.get("/metrics", include_in_schema=False)
    def metrics(authorization: Annotated[str, Header()] = "") -> Response:
        expected = get_settings().metrics_token
        if expected is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        if not hmac.compare_digest(authorization.encode(), f"Bearer {expected.get_secret_value()}".encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED)
        registry = CollectorRegistry()
        by_status = Gauge("atm_backups", "Backups by status", ["status"], registry=registry)
        by_job = Gauge("atm_jobs", "Jobs by status", ["status"], registry=registry)
        size = Gauge("atm_repository_physical_bytes", "Repository size", ["device_id"], registry=registry)
        healthy = Gauge("atm_repository_healthy", "0 when damaged", ["device_id"], registry=registry)
        latest = Gauge("atm_last_backup_timestamp_seconds", "Last backup", ["device_id"], registry=registry)
        with session_scope() as db:
            for name, count in db.execute(select(Backup.status, func.count()).group_by(Backup.status)):
                by_status.labels(name).set(count)
            for name, count in db.execute(select(Job.status, func.count()).group_by(Job.status)):
                by_job.labels(name).set(count)
            for repository in db.scalars(select(Repository)):
                size.labels(str(repository.device_id)).set(repository.physical_bytes)
                healthy.labels(str(repository.device_id)).set(repository.integrity != "corrupt")
            for device_id, at in db.execute(
                select(Device.id, func.max(Backup.finished_at)).join(Backup)
                .where(Backup.seq.is_not(None)).group_by(Device.id)
            ):  # fmt: skip
                if at:
                    latest.labels(str(device_id)).set(at.timestamp())
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    return app
