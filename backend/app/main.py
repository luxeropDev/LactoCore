from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import (
    ai,
    animals,
    anomalies,
    auth,
    events,
    herd,
    identity,
    imports,
    merge,
    misc,
    ml,
    tasks,
)
from app.core.config import get_settings
from app.core.i18n import LocalizationMiddleware
from app.db.session import engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()
_problems = settings.validate_runtime()
if _problems:
    raise RuntimeError("Небезопасная конфигурация для production: " + "; ".join(_problems))

@asynccontextmanager
async def lifespan(_app: FastAPI):
    recover_interrupted_imports()
    try:
        from app.services import jobs

        jobs.recover_stale()
        jobs.start_workers()  # DB-backed queue: safe with several uvicorn workers / replicas
    except Exception:
        logging.getLogger("lactocore").exception("job workers not started")
    yield


def recover_interrupted_imports() -> None:
    """Imports run in a thread of this process; after a restart none can still be running.

    A job left in ``running``/``queued`` (crash, redeploy) would otherwise block every later
    import. Its transaction was never committed, so no partial data exists — mark it failed.
    """
    from datetime import UTC, datetime

    from sqlalchemy import select, update

    from app.db.session import SessionLocal
    from app.models import BackgroundJob, ImportJob

    try:
        with SessionLocal() as db:
            cond = ImportJob.status.in_(["running", "queued"])
            # the first-start import runs in the worker process, not here: leave it alone while its job is active
            if db.scalar(select(BackgroundJob.id).where(BackgroundJob.kind == "seed.import", BackgroundJob.status.in_(["queued", "running"])).limit(1)):
                cond = cond & (ImportJob.username != "system")
            n = db.execute(update(ImportJob).where(cond)
                           .values(status="failed", stage="Прервано", finished_at=datetime.now(UTC),
                                   error="Импорт прерван перезапуском сервера. Данные не записаны; запустите импорт повторно.")).rowcount
            db.commit()
            if n:
                logging.getLogger("lactocore").warning("marked %s interrupted import job(s) as failed", n)
    except Exception:  # database not migrated yet etc. — never block startup
        logging.getLogger("lactocore").exception("could not check interrupted imports")


app = FastAPI(
    lifespan=lifespan,
    title="LactoCore API",
    version="3.0.0",
    description="Цифровой паспорт КРС: реестр, история событий, импорт Excel, контроль качества данных, аналитика и безопасный ИИ-ассистент.",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
# Kazakh UI: translate server-generated texts of JSON responses (Accept-Language: kk). Russian responses pass through.
app.add_middleware(LocalizationMiddleware)


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": {"status": exc.status_code, "message": exc.detail}, "detail": exc.detail}, status_code=exc.status_code,
                        headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    fields = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query", "path"))
        msg = e.get("msg", "").replace("Value error, ", "")
        fields.append({"field": loc, "message": msg})
    text_msg = "; ".join(f"{f['field']}: {f['message']}" if f["field"] else f["message"] for f in fields)
    return JSONResponse({"error": {"status": 422, "message": "Проверьте введённые данные", "fields": fields}, "detail": text_msg}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    logging.getLogger("lactocore").exception("Unhandled error")
    return JSONResponse({"error": {"status": 500, "message": "Внутренняя ошибка сервера"}, "detail": "Внутренняя ошибка сервера"}, status_code=500)


for r in (auth.router, merge.router, animals.router, animals.dict_router, events.router, herd.router, anomalies.router, identity.router,
          imports.router, ml.router, ml.jobs_router, tasks.router, misc.reports, ai.router, misc.audit_router, misc.settings_router, misc.public):
    app.include_router(r)


@app.get("/api/health", tags=["system"], summary="Liveness: процесс API работает и база данных отвечает")
def health():
    with engine.connect() as c:
        c.execute(text("select 1"))
    return {"status": "ok"}


@app.get("/api/health/ready", tags=["system"], summary="Готовность по компонентам: БД, миграции, worker, первичные данные, ML")
def ready():
    from app.services.readiness import readiness

    return readiness()
