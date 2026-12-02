import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text

from app.core import database
from app.core.config import settings
from app.core.context import request_id, request_ip
from app.core.errors import install_error_handlers
from app.routers import admin, auth, inventory, notifications, orders, products, reports, tenders

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("sawich")


def _close_expired_tenders() -> None:
    from app.services import tender_service
    with database.SessionLocal() as db:
        n = tender_service.close_expired(db)
        db.commit()
        if n:
            logger.info("closed %s expired tender(s)", n)


def _reconcile() -> None:
    from app.services import inventory_service
    with database.SessionLocal() as db:
        mismatches = inventory_service.reconcile_ledger(db)
        db.commit()
        if mismatches:
            logger.error("stock ledger mismatch: %s", mismatches)


async def _loop(fn, every_seconds: int) -> None:
    while True:
        try:
            await run_in_threadpool(fn)
        except Exception:  # keep the scheduler alive
            logger.exception("scheduled job %s failed", fn.__name__)
        await asyncio.sleep(every_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_for_runtime()
    tasks = []
    if settings.enable_scheduler:
        tasks.append(asyncio.create_task(_loop(_close_expired_tenders, 60)))
        tasks.append(asyncio.create_task(_loop(_reconcile, 24 * 3600)))  # nightly reconciliation
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
install_error_handlers(app)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=False,
    allow_methods=["*"], allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)


@app.middleware("http")
async def context_and_security_headers(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    fwd = request.headers.get("x-forwarded-for")
    request_id.set(rid)
    request_ip.set(fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else None))
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    if settings.environment == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/health", tags=["Health"])
def health():
    with database.engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}


API = "/api/v1"
for module in (auth, admin, products, inventory, orders, tenders, notifications, reports):
    app.include_router(module.router, prefix=API)
