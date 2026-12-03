from http.cookiejar import Cookie, CookieJar
from uuid import UUID

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

router = APIRouter(prefix="/v1/auth", tags=["identity"])

REQUEST_HEADERS = (
    "cookie", "content-type", "origin", "user-agent",
    "sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest",
)
RESPONSE_HEADERS = ("content-type", "location", "retry-after")


class SessionUser(BaseModel):
    id: UUID


class IdentitySession(BaseModel):
    user: SessionUser


class IdentityUnavailable(Exception):
    pass


class DiscardCookies(CookieJar):
    def set_cookie(self, cookie: Cookie) -> None:
        # The shared HTTP client must never reuse a browser's session cookie.
        return


def request_headers(request: Request) -> dict[str, str]:
    return {key: request.headers[key] for key in REQUEST_HEADERS if key in request.headers}


def copy_cookies(upstream: httpx.Response, response: Response) -> None:
    for cookie in upstream.headers.get_list("set-cookie"):
        response.headers.append("set-cookie", cookie)


def session_error(response: Response, status: int, code: str) -> JSONResponse:
    error = JSONResponse({"error": code}, status_code=status)
    for header, value in response.headers.raw:
        if header == b"set-cookie":
            error.raw_headers.append((header, value))
    return error


def get_identity_session(
    client: httpx.Client, request: Request, response: Response,
) -> IdentitySession | None:
    try:
        upstream = client.get(
            "/v1/auth/get-session",
            headers=request_headers(request),
        )
        upstream.raise_for_status()
        copy_cookies(upstream, response)
        result = upstream.json()
        return None if result is None else IdentitySession.model_validate(result)
    except (httpx.HTTPError, ValueError) as error:
        raise IdentityUnavailable from error


@router.post("/sign-up/email")
@router.post("/sign-in/email")
@router.post("/sign-out")
@router.post("/revoke-sessions")
@router.post("/request-password-reset")
@router.post("/reset-password")
@router.get("/verify-email")
async def forward_auth(request: Request) -> Response:
    # Fixed routes keep the identity service's session lookup private.
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 65_536:
            return JSONResponse({"error": "request_too_large"}, status_code=413)

    client: httpx.Client = request.app.state.identity
    url = httpx.URL(request.url.path, query=request.scope["query_string"])
    try:
        upstream = await run_in_threadpool(
            client.request, request.method, url,
            headers=request_headers(request), content=bytes(body),
        )
    except httpx.HTTPError as error:
        raise IdentityUnavailable from error
    response = Response(
        upstream.content,
        status_code=upstream.status_code,
        headers={key: upstream.headers[key] for key in RESPONSE_HEADERS if key in upstream.headers},
    )
    copy_cookies(upstream, response)
    return response


@router.get("/reset-password/{token}")
async def forward_password_reset_link(request: Request, token: str) -> Response:
    if not token.isascii() or not token.replace("-", "").replace("_", "").isalnum():
        return JSONResponse({"error": "invalid_token"}, status_code=400)
    return await forward_auth(request)
