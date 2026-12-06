import os
from contextlib import asynccontextmanager

from psycopg.conninfo import conninfo_to_dict
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from .core.database import create_pool
from .routes import api_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    with create_pool() as database:
        settings = conninfo_to_dict(database.conninfo)
        requested = os.environ.get("CASELOOP_DEMO_MODE") == "1"
        if requested and os.environ.get("NODE_ENV") == "production":
            raise ValueError("Demo mode is for local development.")
        local_database = settings.get("host") in {"localhost", "127.0.0.1", "::1"}
        if requested and (not local_database or settings.get("hostaddr")):
            raise ValueError("Demo mode requires a loopback database.")
        app.state.demo_enabled = requested
        app.state.database = database
        yield


app = FastAPI(title="CaseLoop API", version="0.1.0", lifespan=lifespan)
app.include_router(api_router)


@app.exception_handler(PoolTimeout)
def database_unavailable(request: Request, error: PoolTimeout):
    return JSONResponse({"error": "database_unavailable"}, status_code=503)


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
