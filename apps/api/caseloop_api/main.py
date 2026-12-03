import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import account, activity, cases, files, identity, matching, matters, people, verification, workspace
from psycopg_pool import PoolTimeout
from .database import create_pool


@asynccontextmanager
async def lifespan(app: FastAPI):
    with create_pool() as database, httpx.Client(
        base_url=os.environ.get("CASELOOP_IDENTITY_ORIGIN", "http://127.0.0.1:4001"),
        cookies=identity.DiscardCookies(),
        timeout=5,
        trust_env=False,
    ) as identity_client:
        app.state.database = database
        app.state.identity = identity_client
        yield


app = FastAPI(title="CaseLoop API", version="0.1.0", lifespan=lifespan)
app.include_router(identity.router)
app.include_router(account.router)
app.include_router(cases.router)
app.include_router(matters.router)
app.include_router(people.router)
app.include_router(files.router)
app.include_router(verification.router)
app.include_router(matching.router)
app.include_router(workspace.router)
app.include_router(activity.router)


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


@app.exception_handler(identity.IdentityUnavailable)
def identity_unavailable(request: Request, error: identity.IdentityUnavailable):
    return JSONResponse({"error": "auth_unavailable"}, status_code=503)


@app.get("/healthz", tags=["health"])
def health() -> dict[str, str | bool]:
    return {"ok": True, "service": "caseloop-api", "version": app.version}
