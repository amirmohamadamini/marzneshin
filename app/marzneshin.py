import logging
import re
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi_pagination import add_pagination
from sqlalchemy import make_url
from uvicorn import Config, Server

from app.config.env import (
    SQLALCHEMY_DATABASE_URL,
    DEBUG,
    DOCS,
    HOME_PAGE_TEMPLATE,
    UVICORN_HOST,
    UVICORN_PORT,
    UVICORN_SSL_CERTFILE,
    UVICORN_SSL_KEYFILE,
    UVICORN_UDS,
    DASHBOARD_PATH,
    TASKS_RECORD_USER_USAGES_INTERVAL,
    TASKS_REVIEW_USERS_INTERVAL,
    TASKS_EXPIRE_DAYS_REACHED_INTERVAL,
    TASKS_RESET_USER_DATA_USAGE,
)
from app.body_limit import LimitBody
from app.dashboard import DashboardFiles
from app.security_headers import SecurityHeaders
from app.db.quotas import QuotaError
from app.models.admin import InvalidAdmin
from app.models.user import InvalidExpiry
from app.utils.system import is_loopback
from app.tasks.admin_quotas import review_admin_quotas
from app.templates import render_template
from . import __version__, marznode
from .routes import api_router
from .tasks import (
    nodes_startup,
    record_user_usages,
    reset_user_data_usage,
    review_users,
    expire_days_reached,
)
from .webhooks import webhooks_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    try:
        await nodes_startup()
        yield
    finally:
        if scheduler.running:
            scheduler.shutdown()
        for node_id in list(marznode.nodes):
            await marznode.operations.remove_node(node_id)


app = FastAPI(
    title="MarzneshinAPI",
    description="Unified GUI Censorship Resistant Solution Powered by Xray",
    version=__version__,
    lifespan=lifespan,
    docs_url="/docs" if DOCS else None,
    redoc_url="/redoc" if DOCS else None,
    openapi_url="/openapi.json" if DOCS else None,
)

app.webhooks.include_router(webhooks_router)

app.include_router(api_router)
add_pagination(app)


@app.get("/", response_class=HTMLResponse)
def home_page():
    return render_template(HOME_PAGE_TEMPLATE)


# Added first, so that its errors get the headers of the others.
app.add_middleware(LimitBody)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(SecurityHeaders)

scheduler = AsyncIOScheduler(timezone="UTC")
scheduler.add_job(
    record_user_usages,
    "interval",
    coalesce=True,
    seconds=TASKS_RECORD_USER_USAGES_INTERVAL,
)
scheduler.add_job(
    review_admin_quotas,
    "interval",
    seconds=TASKS_REVIEW_USERS_INTERVAL,
    coalesce=True,
    max_instances=1,
)
scheduler.add_job(
    review_users,
    "interval",
    seconds=TASKS_REVIEW_USERS_INTERVAL,
    coalesce=True,
    max_instances=1,
)
scheduler.add_job(
    expire_days_reached,
    "interval",
    seconds=TASKS_EXPIRE_DAYS_REACHED_INTERVAL,
    coalesce=True,
    max_instances=1,
)
scheduler.add_job(
    reset_user_data_usage,
    "interval",
    seconds=TASKS_RESET_USER_DATA_USAGE,
    coalesce=True,
)


@app.exception_handler(QuotaError)
async def quota_error(request: Request, exc: QuotaError):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidExpiry)
async def invalid_expiry(request: Request, exc: InvalidExpiry):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": {"expire_strategy": str(exc)}},
    )


@app.exception_handler(InvalidAdmin)
async def invalid_admin(request: Request, exc: InvalidAdmin):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": str(exc)},
    )


@app.exception_handler(RequestValidationError)
def validation_exception_handler(
    request: Request, exc: RequestValidationError
):
    details = {}
    for error in exc.errors():
        details[error["loc"][-1]] = error.get("msg")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=jsonable_encoder({"detail": details}),
    )


class HideTokens(logging.Filter):
    """Mask JWTs and subscription keys that a client sent in a URL."""

    TOKEN = re.compile(r"(token=|/sub/[^/\s?\"']+/)[^/?&\s\"']+")

    def filter(self, record: logging.LogRecord) -> bool:
        # The access log formatter needs the arguments, so keep their number.
        if isinstance(record.args, tuple):
            record.args = tuple(map(self._mask, record.args))
        record.msg = self._mask(record.msg)
        return True

    def _mask(self, value):
        if isinstance(value, str):
            return self.TOKEN.sub(r"\1***", value)
        return value


def hide_tokens_in_logs():
    """Call after creating uvicorn's Config, which sets up logging anew."""
    # Logger filters do not apply to child loggers, so name each one.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi"):
        logging.getLogger(name).addFilter(HideTokens())


def warn_about_settings():
    if make_url(SQLALCHEMY_DATABASE_URL).password == "12341234":
        logger.warning(
            "The database still uses the default password of old installers. "
            "Change it as described in docs/migration.md, Database passwords."
        )
    if not (UVICORN_UDS or UVICORN_SSL_CERTFILE or is_loopback(UVICORN_HOST)):
        logger.warning(
            "The panel listens on %s without TLS, so logins can be read on "
            "the network. Set UVICORN_HOST to 127.0.0.1 behind a TLS reverse "
            "proxy, or set UVICORN_SSL_CERTFILE and UVICORN_SSL_KEYFILE.",
            UVICORN_HOST,
        )


async def main():
    warn_about_settings()
    if not DEBUG:
        app.mount(
            DASHBOARD_PATH,
            DashboardFiles(directory="dashboard/dist", html=True),
            name="dashboard",
        )
        app.mount(
            "/static/",
            DashboardFiles(directory="dashboard/dist/static"),
            name="static",
        )
        app.mount(
            "/locales/",
            DashboardFiles(directory="dashboard/dist/locales"),
            name="locales",
        )
    scheduler.start()
    cfg = Config(
        app=app,
        host=UVICORN_HOST,
        port=UVICORN_PORT,
        uds=(None if DEBUG else UVICORN_UDS),
        ssl_certfile=UVICORN_SSL_CERTFILE,
        ssl_keyfile=UVICORN_SSL_KEYFILE,
        workers=1,
        reload=DEBUG,
        log_level=logging.DEBUG if DEBUG else logging.INFO,
    )
    hide_tokens_in_logs()
    server = Server(cfg)
    await server.serve()
