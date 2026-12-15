from fastapi import APIRouter

from .endpoints import (
    account,
    admin,
    auth,
    advocates,
    calendar,
    demo,
    documents,
    matters,
    messages,
    notifications,
    proposals,
    requests,
    verification,
)

router = APIRouter(prefix="/v1")
router.include_router(auth.router)
router.include_router(matters.router)
router.include_router(documents.router)
router.include_router(messages.router)
router.include_router(calendar.router)
router.include_router(advocates.router)
router.include_router(proposals.router)
router.include_router(requests.router)
router.include_router(admin.router)
router.include_router(verification.router)
router.include_router(notifications.router)
router.include_router(account.router)
router.include_router(demo.router)
