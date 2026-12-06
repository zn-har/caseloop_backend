from fastapi import APIRouter, HTTPException, Request, Response

from ..auth.auth import DEMO_COOKIE, DemoRole

router = APIRouter(prefix="/v1/demo", tags=["local demo"])


@router.post("/workspace/{role}", status_code=204)
def select_workspace(role: DemoRole, request: Request, response: Response) -> None:
    if not request.app.state.demo_enabled:
        raise HTTPException(404)
    response.set_cookie(DEMO_COOKIE, role, httponly=True, samesite="strict")


@router.delete("/workspace", status_code=204)
def leave_workspace(response: Response) -> None:
    response.delete_cookie(DEMO_COOKIE, httponly=True, samesite="strict")
