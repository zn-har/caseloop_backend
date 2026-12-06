from fastapi import APIRouter

from . import admin, verification, notifications, account

router = APIRouter()
for module in (admin, verification, notifications, account):
    router.include_router(module.router)
