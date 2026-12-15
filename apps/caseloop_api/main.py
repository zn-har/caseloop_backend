import os
from contextlib import asynccontextmanager
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from .auth.settings import web_origin
from .db.database import create_pool
from .routes.v1.router import router as v1_router


BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def demo_requested() -> bool:
    value = os.environ.get("DEV")
    if value is None:
        try:
            for line in BACKEND_ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
                key, separator, setting = line.partition("=")
                if separator and key.strip() == "DEV":
                    value = setting.split("#", 1)[0].strip().strip("\"'")
        except FileNotFoundError:
            return False
    return value is not None and value.strip().upper() == "TRUE"


@asynccontextmanager
async def lifespan(app: FastAPI):
    with create_pool() as database:
        settings = conninfo_to_dict(database.conninfo)
        requested = demo_requested()
        if requested and os.environ.get("NODE_ENV") == "production":
            raise ValueError("Demo mode is for local development.")
        local_database = settings.get("host") in {"localhost", "127.0.0.1", "::1"}
        if requested and (not local_database or settings.get("hostaddr")):
            raise ValueError("Demo mode requires a loopback database.")
        app.state.demo_enabled = requested
        app.state.database = database
        yield


app = FastAPI(title="CaseLoop API", version="0.1.0", lifespan=lifespan)
app.include_router(v1_router)


@app.exception_handler(PoolTimeout)
def database_unavailable(request: Request, error: PoolTimeout):
    return JSONResponse({"error": "database_unavailable"}, status_code=503)


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def refuse_cross_site_writes(request: Request, call_next):
    """Defence in depth against CSRF, on top of SameSite=Lax session cookies.

    Browsers always send Origin on cross-site writes; a write from any site
    other than the Caseloop web app is refused before it reaches a handler.
    """
    if request.method not in SAFE_METHODS and request.url.path.startswith("/v1/"):
        origin = request.headers.get("origin")
        cross_site = request.headers.get("sec-fetch-site") == "cross-site"
        if (origin is not None and origin != web_origin()) or cross_site:
            return JSONResponse({"error": "cross_site_request"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def protect_versioned_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/v1/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/healthz", tags=["health"])
def health() -> dict[str, str | bool]:
    return {"ok": True, "service": "caseloop-api", "version": app.version}
